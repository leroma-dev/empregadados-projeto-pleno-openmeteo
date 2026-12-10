# Databricks notebook source
# MAGIC %md
# MAGIC # 04_gold
# MAGIC Recria as duas tabelas Gold a partir da Silver e confere as somas e contagens contra a Silver.
# MAGIC A conferencia e bloqueante: qualquer divergencia falha o Job (assert_true).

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

print("Conferencia de precipitacao (Silver x Gold):")
display(rec_chuva)
print("Conferencia de dias acima de 35 C (Silver x Gold):")
display(rec_calor)

# COMMAND ----------

# Bloqueante: se alguma linha diverge, o assert_true falha esta task e o Job.
gold.garantir_conferencia(spark, "chuva_mensal_por_cidade", rec_chuva)
gold.garantir_conferencia(spark, "dias_calor_extremo", rec_calor)
print("Conferencia Gold x Silver: OK")
