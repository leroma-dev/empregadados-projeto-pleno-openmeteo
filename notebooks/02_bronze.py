# Databricks notebook source
# MAGIC %md
# MAGIC # 02_bronze
# MAGIC Ingere a landing de UMA cidade para `clima_openmeteo.bronze.clima_raw` com Auto Loader.
# MAGIC Checkpoint exclusivo por cidade. Re-execucao sem arquivos novos grava 0 linhas.

# COMMAND ----------

import os
import sys

_nb = dbutils.notebook.entry_point.getDbutils().notebook().getContext().notebookPath().get()
sys.path.insert(0, "/Workspace" + os.path.dirname(os.path.dirname(_nb)) + "/src")

from pyspark.sql import functions as F  # noqa: E402

from clima import config  # noqa: E402

# COMMAND ----------

dbutils.widgets.dropdown("cidade", "sao_paulo", list(config.CIDADES.keys()))
dbutils.widgets.text("inicio", config.PERIODO_INICIO)
dbutils.widgets.text("fim", config.PERIODO_FIM)

cidade = dbutils.widgets.get("cidade")
inicio = dbutils.widgets.get("inicio")
fim = dbutils.widgets.get("fim")

origem = config.caminho_landing(cidade)
checkpoint = config.caminho_checkpoint(cidade)
print(f"cidade={cidade} origem={origem} checkpoint={checkpoint} periodo={inicio}..{fim}")

# COMMAND ----------

# Filtro de meses no proprio stream (ano_mes vem do envelope gravado pela extracao).
mes_inicio = inicio[:7]
mes_fim = fim[:7]

landing = (
    spark.readStream.format("cloudFiles")
    .option("cloudFiles.format", "json")
    .option("cloudFiles.schemaLocation", f"{checkpoint}/_schema")
    # Sem isso o Auto Loader le tudo como STRING, inclusive o objeto `resposta`.
    .option("cloudFiles.inferColumnTypes", "true")
    .option("multiLine", "true")
    .load(origem)
    .where((F.col("ano_mes") >= mes_inicio) & (F.col("ano_mes") <= mes_fim))
    .withColumn("_arquivo", F.col("_metadata.file_path"))
    .withColumn("_ingerido_em", F.current_timestamp())
    .withColumn("cidade", F.lit(cidade))
)

consulta = (
    landing.writeStream.format("delta")
    .option("checkpointLocation", checkpoint)
    .outputMode("append")
    .trigger(availableNow=True)
    .toTable(config.TABELA_BRONZE)
)
consulta.awaitTermination()

# COMMAND ----------

# Contagem de linhas ingeridas para esta cidade (o log do run mostra a diferenca entre execucoes).
total = spark.table(config.TABELA_BRONZE).where(F.col("cidade") == cidade).count()
print(f"Bronze, cidade {cidade}: total de linhas = {total}")
