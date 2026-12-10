"""Fixtures compartilhadas: Spark local com Delta e fabricas de envelopes da landing.

Os testes de Spark sao pulados se pyspark ou delta-spark nao estiverem instalados.
"""

import calendar
import json

import pytest


@pytest.fixture(scope="session")
def spark(tmp_path_factory):
    pytest.importorskip("pyspark")
    pytest.importorskip("delta")
    from delta import configure_spark_with_delta_pip
    from pyspark.sql import SparkSession

    warehouse = tmp_path_factory.mktemp("warehouse")
    builder = (
        SparkSession.builder.master("local[2]")
        .appName("testes-clima")
        .config("spark.sql.extensions", "io.delta.sql.DeltaSparkSessionExtension")
        .config(
            "spark.sql.catalog.spark_catalog",
            "org.apache.spark.sql.delta.catalog.DeltaCatalog",
        )
        .config("spark.sql.warehouse.dir", str(warehouse))
        .config("spark.sql.shuffle.partitions", "2")
        .config("spark.ui.enabled", "false")
    )
    sessao = configure_spark_with_delta_pip(builder).getOrCreate()
    sessao.sparkContext.setLogLevel("ERROR")
    sessao.sql("CREATE DATABASE IF NOT EXISTS bronze_t")
    sessao.sql("CREATE DATABASE IF NOT EXISTS silver_t")
    sessao.sql("CREATE DATABASE IF NOT EXISTS gold_t")
    yield sessao
    sessao.stop()


@pytest.fixture
def fabricar_envelope():
    """Gera um envelope da landing para um mes. Os valores sao constantes; ajuste por indice."""

    def _fabricar(
        cidade="sao_paulo",
        ano=2025,
        mes=1,
        temp_max=30.0,
        temp_min=20.0,
        precipitacao=1.0,
        extraido_em="2026-12-10T15:30:05Z",
        ingerido_em="2026-12-10T15:45:00Z",
    ):
        dias = calendar.monthrange(ano, mes)[1]
        daily = {
            "time": [f"{ano:04d}-{mes:02d}-{d:02d}" for d in range(1, dias + 1)],
            "temperature_2m_max": [temp_max] * dias,
            "temperature_2m_min": [temp_min] * dias,
            "precipitation_sum": [precipitacao] * dias,
        }
        return {
            "cidade": cidade,
            "ano_mes": f"{ano:04d}-{mes:02d}",
            "fonte": "https://archive-api.open-meteo.com/v1/archive",
            "extraido_em": extraido_em,
            "_ingerido_em": ingerido_em,
            "dias_esperados": dias,
            "dias_recebidos": dias,
            "sha256_resposta": "nao-usado-na-silver",
            "resposta": {"latitude": -23.5, "longitude": -46.6, "daily": daily},
        }

    return _fabricar


@pytest.fixture
def carregar_bronze(spark):
    """Grava envelopes como tabela Bronze de teste, no mesmo formato JSON do Auto Loader."""

    def _carregar(envelopes):
        linhas = [json.dumps(envelope) for envelope in envelopes]
        df = spark.read.json(spark.sparkContext.parallelize(linhas))
        (
            df.write.format("delta")
            .mode("overwrite")
            .option("overwriteSchema", "true")
            .saveAsTable("bronze_t.clima_raw")
        )
        spark.catalog.clearCache()  # evita plano em cache de uma carga anterior
        return spark.table("bronze_t.clima_raw")

    return _carregar
