"""Testes da Silver: contrato, escopo, dedup, regras de DQ e MERGE idempotente por hash."""

import pytest

from clima import silver

TABELA = "silver_t.clima_diario"
QUARENTENA = "silver_t.clima_quarentena"
INICIO = "2025-01-01"
FIM = "2025-01-31"
HOJE = "2026-12-10"
T1 = "2026-12-10T10:00:00Z"
T2 = "2026-12-11T10:00:00Z"


@pytest.fixture
def tabelas_limpas(spark):
    spark.sql(f"DROP TABLE IF EXISTS {TABELA}")
    spark.sql(f"DROP TABLE IF EXISTS {QUARENTENA}")


def rodar(spark, bronze, inicio=INICIO, fim=FIM, hoje=HOJE):
    resultado = silver.transformar(bronze, inicio=inicio, fim=fim, hoje=hoje)
    metricas = silver.gravar(spark, resultado, "sao_paulo", TABELA, QUARENTENA)
    return resultado, metricas


# --- contrato -----------------------------------------------------------------


def test_contrato_tem_todas_as_colunas_com_comentario(spark, tabelas_limpas):
    silver.criar_tabelas(spark, TABELA, QUARENTENA)
    campos = spark.table(TABELA).schema.fields

    assert [campo.name for campo in campos] == silver.COLUNAS_SILVER
    for campo in campos:
        assert campo.metadata.get("comment"), f"coluna sem COMMENT: {campo.name}"


def test_contrato_tipos_do_dado(spark, tabelas_limpas):
    silver.criar_tabelas(spark, TABELA, QUARENTENA)
    tipos = {campo.name: campo.dataType.simpleString() for campo in spark.table(TABELA).schema.fields}

    assert tipos["data"] == "date"
    assert tipos["temp_max_c"] == "double"
    assert tipos["precipitacao_mm"] == "double"
    assert tipos["extraido_em"] == "timestamp"
    assert tipos["dq_temperatura_suspeita"] == "boolean"


# --- transformacao e escopo ---------------------------------------------------


def test_explode_gera_uma_linha_por_dia(spark, carregar_bronze, fabricar_envelope):
    bronze = carregar_bronze([fabricar_envelope(mes=1)])
    resultado = silver.transformar(bronze, INICIO, FIM, HOJE)

    assert resultado.contagens["bronze_linhas"] == 31
    assert resultado.contagens["origem"] == 31


def test_escopo_separa_futuro_e_fora_do_periodo(spark, carregar_bronze, fabricar_envelope):
    bronze = carregar_bronze([fabricar_envelope(mes=1)])
    # hoje = 10/jan: dias 11 a 31 sao futuros. Periodo 5/jan a 20/jan: dias 1 a 4 ficam fora.
    resultado = silver.transformar(bronze, "2025-01-05", "2025-01-20", "2025-01-10")

    assert resultado.contagens["escopo_futuro"] == 21
    assert resultado.contagens["escopo_fora_periodo"] == 4
    assert resultado.contagens["escopo_dentro"] == 6
    assert resultado.contagens["origem"] == 6


# --- deduplicacao -------------------------------------------------------------


def test_dedup_mantem_a_versao_de_maior_extraido_em(spark, carregar_bronze, fabricar_envelope):
    antiga = fabricar_envelope(precipitacao=1.0, extraido_em=T1)
    nova = fabricar_envelope(precipitacao=2.0, extraido_em=T2)
    bronze = carregar_bronze([antiga, nova])

    resultado = silver.transformar(bronze, INICIO, FIM, HOJE)

    assert resultado.contagens["dedup_removidas"] == 31
    valores = {linha.precipitacao_mm for linha in resultado.origem.collect()}
    assert valores == {2.0}


# --- regras de DQ -------------------------------------------------------------


def test_regra1_chave_nula_falha_o_job(spark, carregar_bronze, fabricar_envelope):
    envelope = fabricar_envelope(mes=1)
    envelope["resposta"]["daily"]["time"][0] = None
    bronze = carregar_bronze([envelope])

    with pytest.raises(silver.ViolacaoDeChaveError):
        silver.transformar(bronze, INICIO, FIM, HOJE)


def test_regra2_temperatura_suspeita_fica_na_silver_com_flag(
    spark, tabelas_limpas, carregar_bronze, fabricar_envelope
):
    envelope = fabricar_envelope(mes=1)
    envelope["resposta"]["daily"]["temperature_2m_max"][4] = 55.0  # fora de -40 a 50
    bronze = carregar_bronze([envelope])

    resultado, _ = rodar(spark, bronze)

    assert resultado.contagens["regra2_temperatura_suspeita"] == 1
    assert resultado.contagens["origem"] == 31  # nao removeu a linha
    suspeitas = resultado.origem.where("dq_temperatura_suspeita").count()
    assert suspeitas == 1


def test_regra3_min_maior_que_max_vai_para_quarentena(
    spark, tabelas_limpas, carregar_bronze, fabricar_envelope
):
    envelope = fabricar_envelope(mes=1)
    envelope["resposta"]["daily"]["temperature_2m_min"][3] = 35.0
    envelope["resposta"]["daily"]["temperature_2m_max"][3] = 30.0
    bronze = carregar_bronze([envelope])

    resultado, _ = rodar(spark, bronze)

    assert resultado.contagens["regra3_min_maior_que_max"] == 1
    assert resultado.contagens["origem"] == 30  # a linha saiu da Silver
    assert spark.table(TABELA).count() == 30
    quarentena = spark.table(QUARENTENA).collect()
    assert len(quarentena) == 1
    assert quarentena[0].motivo == "temp_min_c > temp_max_c"


# --- MERGE idempotente e por hash --------------------------------------------


def test_segunda_execucao_com_mesma_origem_mexe_em_zero_linhas(
    spark, tabelas_limpas, carregar_bronze, fabricar_envelope
):
    bronze = carregar_bronze([fabricar_envelope(mes=1, extraido_em=T1)])

    _, primeira = rodar(spark, bronze)
    _, segunda = rodar(spark, bronze)

    assert primeira["merge_inseridas"] == 31
    assert segunda == {"merge_atualizadas": 0, "merge_inseridas": 0}


def test_revisao_de_valor_atualiza_so_a_linha_alterada(
    spark, tabelas_limpas, carregar_bronze, fabricar_envelope
):
    rodar(spark, carregar_bronze([fabricar_envelope(mes=1, extraido_em=T1)]))

    revisada = fabricar_envelope(mes=1, extraido_em=T2)
    revisada["resposta"]["daily"]["precipitation_sum"][9] = 7.5  # so o dia 10 mudou
    _, metricas = rodar(spark, carregar_bronze([fabricar_envelope(mes=1, extraido_em=T1), revisada]))

    assert metricas == {"merge_atualizadas": 1, "merge_inseridas": 0}
    dia10 = spark.table(TABELA).where("day(data) = 10").collect()[0]
    assert dia10.precipitacao_mm == 7.5


def test_reextracao_sem_mudanca_de_valor_nao_reescreve(
    spark, tabelas_limpas, carregar_bronze, fabricar_envelope
):
    rodar(spark, carregar_bronze([fabricar_envelope(mes=1, extraido_em=T1)]))

    # Mesmos valores, extraido_em mais novo: hash igual, nenhuma linha deve ser mexida.
    reextraida = fabricar_envelope(mes=1, extraido_em=T2)
    _, metricas = rodar(spark, carregar_bronze([fabricar_envelope(mes=1, extraido_em=T1), reextraida]))

    assert metricas == {"merge_atualizadas": 0, "merge_inseridas": 0}


def test_versao_antiga_que_chega_depois_nao_sobrescreve(
    spark, tabelas_limpas, carregar_bronze, fabricar_envelope
):
    nova = fabricar_envelope(mes=1, precipitacao=2.0, extraido_em=T2)
    rodar(spark, carregar_bronze([nova]))

    antiga = fabricar_envelope(mes=1, precipitacao=1.0, extraido_em=T1)
    _, metricas = rodar(spark, carregar_bronze([nova, antiga]))

    assert metricas == {"merge_atualizadas": 0, "merge_inseridas": 0}
    valores = {linha.precipitacao_mm for linha in spark.table(TABELA).collect()}
    assert valores == {2.0}


# --- coleta_em: desempate por ingestao ---------------------------------------

C1 = "2026-12-10T11:00:00Z"
C2 = "2026-12-10T12:00:00Z"


def test_coleta_em_vem_do_ingerido_em_da_bronze(
    spark, tabelas_limpas, carregar_bronze, fabricar_envelope
):
    bronze = carregar_bronze([fabricar_envelope(mes=1, ingerido_em=C1)])
    rodar(spark, bronze)

    # Compara no Spark para nao depender do fuso da sessao.
    iguais = spark.sql(
        f"SELECT count(*) AS n FROM {TABELA} WHERE coleta_em = to_timestamp('{C1}')"
    ).collect()[0].n
    assert iguais == 31


def test_dedup_desempata_por_coleta_em_quando_extraido_em_empata(
    spark, carregar_bronze, fabricar_envelope
):
    antiga_coleta = fabricar_envelope(precipitacao=1.0, extraido_em=T1, ingerido_em=C1)
    nova_coleta = fabricar_envelope(precipitacao=3.0, extraido_em=T1, ingerido_em=C2)
    bronze = carregar_bronze([antiga_coleta, nova_coleta])

    resultado = silver.transformar(bronze, INICIO, FIM, HOJE)

    valores = {linha.precipitacao_mm for linha in resultado.origem.collect()}
    assert valores == {3.0}


def test_merge_desempata_por_coleta_em_quando_extraido_em_empata(
    spark, tabelas_limpas, carregar_bronze, fabricar_envelope
):
    rodar(spark, carregar_bronze([fabricar_envelope(precipitacao=1.0, extraido_em=T1, ingerido_em=C1)]))

    _, metricas = rodar(
        spark,
        carregar_bronze([fabricar_envelope(precipitacao=3.0, extraido_em=T1, ingerido_em=C2)]),
    )

    assert metricas == {"merge_atualizadas": 31, "merge_inseridas": 0}
    valores = {linha.precipitacao_mm for linha in spark.table(TABELA).collect()}
    assert valores == {3.0}


def test_merge_nao_troca_por_coleta_mais_antiga_com_mesma_extraido_em(
    spark, tabelas_limpas, carregar_bronze, fabricar_envelope
):
    rodar(spark, carregar_bronze([fabricar_envelope(precipitacao=3.0, extraido_em=T1, ingerido_em=C2)]))

    _, metricas = rodar(
        spark,
        carregar_bronze([fabricar_envelope(precipitacao=1.0, extraido_em=T1, ingerido_em=C1)]),
    )

    assert metricas == {"merge_atualizadas": 0, "merge_inseridas": 0}
    valores = {linha.precipitacao_mm for linha in spark.table(TABELA).collect()}
    assert valores == {3.0}
