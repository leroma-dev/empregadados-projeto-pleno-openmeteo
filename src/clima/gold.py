"""Camada Gold: tabelas analiticas em SQL e conferencia contra a Silver.

As tabelas ficam em `sql/gold/*.sql` (CREATE OR REPLACE TABLE com COMMENT). Este modulo
preenche os nomes de tabela e confere as somas e contagens com a Silver.
"""

from __future__ import annotations

from pathlib import Path

from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F

from clima import config

TOLERANCIA = 1e-6
PASTA_SQL = Path(__file__).resolve().parents[2] / "sql" / "gold"


def carregar_sql(nome: str) -> str:
    return (PASTA_SQL / f"{nome}.sql").read_text(encoding="utf-8")


def montar_sql(nome: str, tabela_silver: str, tabela_destino: str) -> str:
    return carregar_sql(nome).format(silver=tabela_silver, destino=tabela_destino)


def dividir_comandos(script: str) -> list[str]:
    """Separa um script SQL em comandos. Os scripts da Gold nao usam ';' dentro de strings."""
    return [comando.strip() for comando in script.split(";") if comando.strip()]


def executar_script(spark: SparkSession, script: str) -> None:
    for comando in dividir_comandos(script):
        spark.sql(comando)


def criar_gold(
    spark: SparkSession,
    tabela_silver: str = config.TABELA_SILVER,
    tabela_chuva: str = config.TABELA_GOLD_CHUVA,
    tabela_calor: str = config.TABELA_GOLD_CALOR,
) -> None:
    executar_script(spark, montar_sql("chuva_mensal_por_cidade", tabela_silver, tabela_chuva))
    executar_script(spark, montar_sql("dias_calor_extremo", tabela_silver, tabela_calor))


def _comparar(esperado: DataFrame, obtido: DataFrame, chaves: list[str]) -> DataFrame:
    """Une os dois lados pelas chaves (full outer). Chave ausente em um lado conta como zero."""
    # LEFT JOIN a partir da Silver: toda chave da Silver precisa existir na Gold.
    juntado = esperado.join(obtido, chaves, "left")
    return (
        juntado.withColumn("esperado", F.coalesce(F.col("esperado"), F.lit(0)))
        .withColumn("obtido", F.coalesce(F.col("obtido"), F.lit(0)))
        .withColumn("diferenca", F.abs(F.col("esperado") - F.col("obtido")))
        .withColumn("ok", F.col("diferenca") <= F.lit(TOLERANCIA))
    )


def garantir_conferencia(spark: SparkSession, nome: str, rec: DataFrame) -> None:
    """Falha (assert_true) se alguma linha da conferencia diverge. Bloqueia o Job."""
    divergentes = rec.where(~F.col("ok")).count()
    spark.range(1).select(
        F.assert_true(
            F.lit(divergentes == 0),
            F.lit(f"{nome}: {divergentes} divergencias entre Silver e Gold"),
        )
    ).collect()


def reconciliar_precipitacao(
    spark: SparkSession,
    tabela_silver: str = config.TABELA_SILVER,
    tabela_gold: str = config.TABELA_GOLD_CHUVA,
) -> DataFrame:
    """Soma de precipitacao por cidade: Silver contra a Gold chuva_mensal_por_cidade."""
    esperado = spark.table(tabela_silver).groupBy("cidade").agg(
        F.sum("precipitacao_mm").alias("esperado")
    )
    obtido = spark.table(tabela_gold).groupBy("cidade").agg(
        F.sum("precipitacao_total_mm").alias("obtido")
    )
    return _comparar(esperado, obtido, ["cidade"])


def reconciliar_dias_calor(
    spark: SparkSession,
    tabela_silver: str = config.TABELA_SILVER,
    tabela_gold: str = config.TABELA_GOLD_CALOR,
) -> DataFrame:
    """Contagem de dias acima de 35 C por cidade e ano: Silver contra a Gold dias_calor_extremo."""
    # Base com todas as cidades e anos da Silver, inclusive os que tem zero dias quentes.
    esperado = spark.table(tabela_silver).groupBy(
        "cidade", F.year("data").alias("ano")
    ).agg(F.count_if(F.col("temp_max_c") > 35).alias("esperado"))
    obtido = spark.table(tabela_gold).groupBy("cidade", "ano").agg(
        F.sum("dias_acima_35c").alias("obtido")
    )
    return _comparar(esperado, obtido, ["cidade", "ano"])
