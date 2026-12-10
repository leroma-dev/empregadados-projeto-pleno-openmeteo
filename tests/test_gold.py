"""Testes da Gold: agregacoes das duas tabelas, comentarios e conferencia contra a Silver."""

from datetime import date

import pytest

from clima import gold

FONTE = "silver_t.fonte_gold"
CHUVA = "gold_t.chuva_mensal_por_cidade"
CALOR = "gold_t.dias_calor_extremo"
ESQUEMA = (
    "cidade string, data date, temp_max_c double, temp_min_c double, precipitacao_mm double"
)


@pytest.fixture
def fonte(spark):
    """Silver de teste com uma cidade sem chuva nula e outra com precipitacao nula em um dia."""
    linhas = [
        ("a", date(2025, 1, 1), 30.0, 20.0, 2.0),
        ("a", date(2025, 1, 2), 36.0, 21.0, 0.0),
        ("a", date(2025, 2, 1), 35.0, 22.0, 5.0),  # 35 nao conta: a regra e maior que 35
        ("b", date(2025, 1, 1), 37.0, 25.0, None),
        ("b", date(2025, 1, 2), 38.0, 26.0, 1.5),
    ]
    spark.createDataFrame(linhas, ESQUEMA).write.format("delta").mode("overwrite").saveAsTable(FONTE)
    return FONTE


@pytest.fixture
def gold_criado(spark, fonte):
    gold.criar_gold(spark, fonte, CHUVA, CALOR)
    return CHUVA, CALOR


def test_chuva_mensal_agrega_por_cidade_e_mes(spark, gold_criado):
    linhas = spark.table(CHUVA).where("cidade = 'a'").orderBy("mes").collect()

    assert [(l.mes, l.precipitacao_total_mm, l.dias_com_chuva) for l in linhas] == [
        (1, 2.0, 1),
        (2, 5.0, 1),
    ]


def test_dias_calor_conta_acima_de_35_estritamente(spark, gold_criado):
    a = spark.table(CALOR).where("cidade = 'a'").collect()
    b = spark.table(CALOR).where("cidade = 'b'").collect()

    assert [(l.ano, l.dias_acima_35c) for l in a] == [(2025, 1)]
    assert [(l.ano, l.dias_acima_35c) for l in b] == [(2025, 2)]


def test_tabelas_gold_tem_comentario_de_tabela(spark, gold_criado):
    for tabela in (CHUVA, CALOR):
        assert spark.catalog.getTable(tabela).description, f"sem COMMENT: {tabela}"


def test_reconciliacao_precipitacao_bate_com_a_silver(spark, gold_criado):
    rec = gold.reconciliar_precipitacao(spark, FONTE, CHUVA)

    assert rec.count() == 2
    assert rec.where("NOT ok").count() == 0
    assert all(linha.diferenca <= gold.TOLERANCIA for linha in rec.collect())


def test_reconciliacao_dias_calor_bate_com_a_silver(spark, gold_criado):
    rec = gold.reconciliar_dias_calor(spark, FONTE, CALOR)

    assert rec.where("NOT ok").count() == 0


def test_reconciliacao_detecta_linha_faltando_na_gold(spark, gold_criado):
    spark.sql(f"DELETE FROM {CHUVA} WHERE cidade = 'a' AND mes = 2")

    rec = gold.reconciliar_precipitacao(spark, FONTE, CHUVA)

    divergentes = [linha.cidade for linha in rec.where("NOT ok").collect()]
    assert divergentes == ["a"]


COMENTARIOS_ESPERADOS = {
    CHUVA: [
        "cidade",
        "ano",
        "mes",
        "precipitacao_total_mm",
        "dias_com_chuva",
    ],
    CALOR: ["cidade", "ano", "dias_acima_35c"],
}


def test_todas_as_colunas_gold_tem_comentario(spark, gold_criado):
    for tabela, colunas in COMENTARIOS_ESPERADOS.items():
        campos = {campo.name: campo for campo in spark.table(tabela).schema.fields}
        assert set(campos) == set(colunas), tabela
        for nome in colunas:
            assert campos[nome].metadata.get("comment"), f"{tabela}.{nome} sem COMMENT"


def test_comentarios_sobrevivem_a_recriacao(spark, gold_criado, fonte):
    gold.criar_gold(spark, fonte, CHUVA, CALOR)  # segunda execucao

    campos = {campo.name: campo for campo in spark.table(CHUVA).schema.fields}
    assert campos["precipitacao_total_mm"].metadata.get("comment")


def test_dividir_comandos_separa_por_ponto_e_virgula():
    script = "CREATE TABLE t AS SELECT 1;\n\nALTER TABLE t ALTER COLUMN c COMMENT 'x';\n"
    assert gold.dividir_comandos(script) == [
        "CREATE TABLE t AS SELECT 1",
        "ALTER TABLE t ALTER COLUMN c COMMENT 'x'",
    ]


def test_sql_das_tabelas_usa_create_or_replace_com_comment():
    for nome in ("chuva_mensal_por_cidade", "dias_calor_extremo"):
        sql = gold.carregar_sql(nome)
        assert "CREATE OR REPLACE TABLE" in sql
        assert "COMMENT '" in sql
        assert "{silver}" in sql and "{destino}" in sql


# --- conferencia bloqueante (commit 8) ---------------------------------------


def test_garantir_conferencia_passa_quando_tudo_bate(spark, gold_criado):
    rec = gold.reconciliar_precipitacao(spark, FONTE, CHUVA)
    gold.garantir_conferencia(spark, "chuva", rec)  # nao deve levantar


def test_garantir_conferencia_falha_na_divergencia_de_soma(spark, gold_criado):
    spark.sql(f"DELETE FROM {CHUVA} WHERE cidade = 'a' AND mes = 2")
    rec = gold.reconciliar_precipitacao(spark, FONTE, CHUVA)

    with pytest.raises(Exception, match="chuva: 1 divergencias"):
        gold.garantir_conferencia(spark, "chuva", rec)


def test_left_join_falha_quando_cidade_inteira_some_da_gold(spark, gold_criado):
    spark.sql(f"DELETE FROM {CHUVA} WHERE cidade = 'b'")
    rec = gold.reconciliar_precipitacao(spark, FONTE, CHUVA)

    with pytest.raises(Exception, match="divergencias"):
        gold.garantir_conferencia(spark, "chuva", rec)


def test_dias_calor_falha_quando_gold_diz_mais_dias_do_que_a_silver(spark, gold_criado):
    spark.sql(f"UPDATE {CALOR} SET dias_acima_35c = 5 WHERE cidade = 'a'")
    rec = gold.reconciliar_dias_calor(spark, FONTE, CALOR)

    with pytest.raises(Exception, match="divergencias"):
        gold.garantir_conferencia(spark, "calor", rec)
