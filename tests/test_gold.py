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


def test_sql_das_tabelas_usa_create_or_replace_com_comment():
    for nome in ("chuva_mensal_por_cidade", "dias_calor_extremo"):
        sql = gold.carregar_sql(nome)
        assert "CREATE OR REPLACE TABLE" in sql
        assert "COMMENT '" in sql
        assert "{silver}" in sql and "{destino}" in sql
