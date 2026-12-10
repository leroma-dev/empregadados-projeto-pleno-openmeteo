# Databricks notebook source
# MAGIC %md
# MAGIC # 04_gold
# MAGIC Recria as duas tabelas Gold a partir da Silver e confere as somas e contagens contra a Silver.

# COMMAND ----------

import os
import sys

_nb = dbutils.notebook.entry_point.getDbutils().notebook().getContext().notebookPath().get()
sys.path.insert(0, "/Workspace" + os.path.dirname(os.path.dirname(_nb)) + "/src")

from clima import config  # noqa: E402
from clima import gold  # noqa: E402

# COMMAND ----------

gold.criar_gold(spark)
print(f"Gold recriada: {config.TABELA_GOLD_CHUVA} e {config.TABELA_GOLD_CALOR}")

# COMMAND ----------

rec_chuva = gold.reconciliar_precipitacao(spark)
rec_calor = gold.reconciliar_dias_calor(spark)

divergentes_chuva = rec_chuva.where("NOT ok").count()
divergentes_calor = rec_calor.where("NOT ok").count()

print(f"Conferencia de precipitacao (Silver x Gold): {divergentes_chuva} cidades divergentes")
display(rec_chuva)
print(f"Conferencia de dias acima de 35 C (Silver x Gold): {divergentes_calor} linhas divergentes")
display(rec_calor)
