"""Camada Silver: contrato `silver.clima_diario`, Data Quality e MERGE idempotente.

Fluxo (spec, secoes 6 e 7):
1. explode dos arrays de `daily` da Bronze em uma linha por (cidade, dia);
2. conversao de tipos (DATE, DOUBLE, TIMESTAMP);
3. escopo: descarta datas futuras e datas fora do periodo pedido, com contagem;
4. dedup por (cidade, data), mantendo a maior `extraido_em`;
5. regras de DQ:
   - regra 1: chave nula ou repetida falha o Job;
   - regra 2: temperatura fora de -40 a 50 C recebe a flag `dq_temperatura_suspeita`;
   - regra 3: temp_min > temp_max vai para a quarentena e sai da Silver;
6. `hash_conteudo` (SHA-256 dos valores do dia) e MERGE por (cidade, data), que atualiza
   so quando `extraido_em` e maior e o hash mudou.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from pyspark.sql import DataFrame, SparkSession, Window
from pyspark.sql import functions as F

from clima import config

# Faixa de temperatura plausivel (spec, secao 7, regra 2).
TEMP_MIN_PLAUSIVEL = -40.0
TEMP_MAX_PLAUSIVEL = 50.0

COLUNAS_SILVER = [
    "cidade",
    "data",
    "temp_max_c",
    "temp_min_c",
    "precipitacao_mm",
    "extraido_em",
    "coleta_em",
    "hash_conteudo",
    "dq_temperatura_suspeita",
    "_atualizado_em",
]

DDL_SILVER = """
CREATE TABLE IF NOT EXISTS {tabela} (
  cidade STRING COMMENT 'Identificador da cidade (chave de CIDADES)',
  data DATE COMMENT 'Dia da observação, no fuso America/Sao_Paulo',
  temp_max_c DOUBLE COMMENT 'Temperatura máxima do dia, em °C',
  temp_min_c DOUBLE COMMENT 'Temperatura mínima do dia, em °C',
  precipitacao_mm DOUBLE COMMENT 'Precipitação total do dia, em mm',
  extraido_em TIMESTAMP COMMENT 'Quando a extração gerou este registro (UTC). É a versão usada no MERGE',
  coleta_em TIMESTAMP COMMENT 'Quando o arquivo foi ingerido na Bronze (_ingerido_em). Desempata versões com a mesma extraido_em',
  hash_conteudo STRING COMMENT 'SHA-256 dos valores do dia (temp_max_c, temp_min_c, precipitacao_mm). O MERGE só atualiza se mudar',
  dq_temperatura_suspeita BOOLEAN COMMENT 'Verdadeiro se a máxima ou a mínima estão fora de -40 °C a 50 °C',
  _atualizado_em TIMESTAMP COMMENT 'Quando o MERGE gravou esta versão'
)
USING DELTA
COMMENT 'Uma linha por cidade e dia, na versão mais recente extraída. Escopo: período e cidades do parâmetro'
"""

DDL_QUARENTENA = """
CREATE TABLE IF NOT EXISTS {tabela} (
  cidade STRING COMMENT 'Identificador da cidade (chave de CIDADES)',
  data DATE COMMENT 'Dia da observação, no fuso America/Sao_Paulo',
  temp_max_c DOUBLE COMMENT 'Temperatura máxima do dia, em °C',
  temp_min_c DOUBLE COMMENT 'Temperatura mínima do dia, em °C',
  precipitacao_mm DOUBLE COMMENT 'Precipitação total do dia, em mm',
  extraido_em TIMESTAMP COMMENT 'Quando a extração gerou este registro (UTC)',
  motivo STRING COMMENT 'Regra de DQ que mandou o registro para a quarentena'
)
USING DELTA
COMMENT 'Registros da Bronze que violam regra de DQ e saíram da Silver'
"""

SQL_MERGE = """
MERGE INTO {tabela} AS t
USING origem AS s
ON t.cidade = s.cidade AND t.data = s.data
WHEN MATCHED AND s.hash_conteudo <> t.hash_conteudo
  AND (
    s.extraido_em > t.extraido_em
    OR (s.extraido_em = t.extraido_em AND s.coleta_em > t.coleta_em)
  )
  THEN UPDATE SET *
WHEN NOT MATCHED THEN INSERT *
"""


class ViolacaoDeChaveError(Exception):
    """Chave (cidade, data) nula ou repetida depois da deduplicacao. Falha o Job."""


@dataclass
class ResultadoSilver:
    origem: DataFrame
    quarentena: DataFrame
    contagens: dict[str, int] = field(default_factory=dict)


def explodir(bronze: DataFrame) -> DataFrame:
    """Uma linha por (cidade, dia), com tipos do contrato."""
    dias = F.arrays_zip(
        F.col("resposta.daily.time").alias("data"),
        F.col("resposta.daily.temperature_2m_max").alias("temp_max_c"),
        F.col("resposta.daily.temperature_2m_min").alias("temp_min_c"),
        F.col("resposta.daily.precipitation_sum").alias("precipitacao_mm"),
    )
    return (
        bronze.select(
            F.col("cidade"),
            F.to_timestamp(F.col("extraido_em")).alias("extraido_em"),
            F.to_timestamp(F.col("_ingerido_em")).alias("coleta_em"),
            F.explode(dias).alias("d"),
        )
        .select(
            "cidade",
            F.col("d.data").cast("date").alias("data"),
            F.col("d.temp_max_c").cast("double").alias("temp_max_c"),
            F.col("d.temp_min_c").cast("double").alias("temp_min_c"),
            F.col("d.precipitacao_mm").cast("double").alias("precipitacao_mm"),
            "extraido_em",
            "coleta_em",
        )
    )


def _fora_da_faixa(coluna: str) -> F.Column:
    fora = (F.col(coluna) < TEMP_MIN_PLAUSIVEL) | (F.col(coluna) > TEMP_MAX_PLAUSIVEL)
    return F.coalesce(fora, F.lit(False))


def transformar(
    bronze: DataFrame,
    inicio: str,
    fim: str,
    hoje: str,
) -> ResultadoSilver:
    """Aplica escopo, dedup, DQ e hash. Nao grava nada: so monta a origem do MERGE."""
    contagens: dict[str, int] = {}
    dias = explodir(bronze)
    contagens["bronze_linhas"] = dias.count()

    nulos = dias.where(F.col("cidade").isNull() | F.col("data").isNull()).count()
    contagens["regra1_chave_nula"] = nulos
    if nulos:
        raise ViolacaoDeChaveError(f"{nulos} linhas com cidade ou data nula na Bronze")

    # Escopo com contagem por motivo. Futuro tem prioridade sobre periodo.
    data_inicio = F.to_date(F.lit(inicio))
    data_fim = F.to_date(F.lit(fim))
    data_hoje = F.to_date(F.lit(hoje))
    futuro = F.col("data") > data_hoje
    fora_periodo = (F.col("data") < data_inicio) | (F.col("data") > data_fim)
    contagens["escopo_futuro"] = dias.where(futuro).count()
    contagens["escopo_fora_periodo"] = dias.where(~futuro & fora_periodo).count()
    dentro = dias.where(~futuro & ~fora_periodo)
    contagens["escopo_dentro"] = dentro.count()

    # Dedup: fica com a maior extraido_em por (cidade, data).
    janela = Window.partitionBy("cidade", "data").orderBy(
        F.col("extraido_em").desc(), F.col("coleta_em").desc()
    )
    dedup = (
        dentro.withColumn("_ordem", F.row_number().over(janela))
        .where(F.col("_ordem") == 1)
        .drop("_ordem")
    )
    contagens["dedup_removidas"] = contagens["escopo_dentro"] - dedup.count()

    repetidas = (
        dedup.groupBy("cidade", "data").count().where(F.col("count") > 1).count()
    )
    contagens["regra1_chave_repetida"] = repetidas
    if repetidas:
        raise ViolacaoDeChaveError(f"{repetidas} chaves (cidade, data) repetidas apos dedup")

    # Regra 3: min > max vai para a quarentena.
    min_maior = F.coalesce(F.col("temp_min_c") > F.col("temp_max_c"), F.lit(False))
    quarentena = dedup.where(min_maior).withColumn(
        "motivo", F.lit("temp_min_c > temp_max_c")
    )
    contagens["regra3_min_maior_que_max"] = quarentena.count()
    limpo = dedup.where(~min_maior)

    # Regra 2: temperatura fora da faixa plausivel recebe a flag, mas continua na Silver.
    suspeita = _fora_da_faixa("temp_max_c") | _fora_da_faixa("temp_min_c")
    limpo = limpo.withColumn("dq_temperatura_suspeita", suspeita)
    contagens["regra2_temperatura_suspeita"] = limpo.where(
        F.col("dq_temperatura_suspeita")
    ).count()

    origem = (
        limpo.withColumn(
            "hash_conteudo",
            F.sha2(
                F.concat_ws(
                    "|",
                    F.coalesce(F.col("temp_max_c").cast("string"), F.lit("NULL")),
                    F.coalesce(F.col("temp_min_c").cast("string"), F.lit("NULL")),
                    F.coalesce(F.col("precipitacao_mm").cast("string"), F.lit("NULL")),
                ),
                256,
            ),
        )
        .withColumn("_atualizado_em", F.current_timestamp())
        .select(*COLUNAS_SILVER)
    )
    contagens["origem"] = origem.count()

    return ResultadoSilver(origem=origem, quarentena=quarentena, contagens=contagens)


def criar_tabelas(spark: SparkSession, tabela_silver: str, tabela_quarentena: str) -> None:
    spark.sql(DDL_SILVER.format(tabela=tabela_silver))
    spark.sql(DDL_QUARENTENA.format(tabela=tabela_quarentena))


def gravar(
    spark: SparkSession,
    resultado: ResultadoSilver,
    cidade: str,
    tabela_silver: str = config.TABELA_SILVER,
    tabela_quarentena: str = config.TABELA_QUARENTENA,
) -> dict[str, int]:
    """MERGE da origem na Silver e substitui a quarentena da cidade. Retorna linhas mexidas."""
    criar_tabelas(spark, tabela_silver, tabela_quarentena)

    resultado.origem.createOrReplaceTempView("origem")
    metricas = spark.sql(SQL_MERGE.format(tabela=tabela_silver)).collect()[0].asDict()

    spark.sql(f"DELETE FROM {tabela_quarentena} WHERE cidade = '{cidade}'")
    if resultado.quarentena.count():
        resultado.quarentena.select(
            "cidade", "data", "temp_max_c", "temp_min_c", "precipitacao_mm", "extraido_em", "motivo"
        ).write.format("delta").mode("append").saveAsTable(tabela_quarentena)

    return {
        "merge_atualizadas": int(metricas.get("num_updated_rows", 0)),
        "merge_inseridas": int(metricas.get("num_inserted_rows", 0)),
    }
