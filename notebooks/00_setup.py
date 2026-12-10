# Databricks notebook source
# MAGIC %md
# MAGIC # 00_setup
# MAGIC Cria o catalogo, os schemas `bronze`/`silver`/`gold`, os volumes `landing` e `checkpoints` e as pastas do pipeline,
# MAGIC somente se ainda nao existirem. Roda como primeira task do Job e pode ser repetido sem efeito colateral.

# COMMAND ----------

import os
import sys

# Torna o pacote `clima` (pasta src/) importavel a partir do notebook dentro do repositorio.
_nb = dbutils.notebook.entry_point.getDbutils().notebook().getContext().notebookPath().get()
sys.path.insert(0, "/Workspace" + os.path.dirname(os.path.dirname(_nb)) + "/src")

from clima import setup_uc  # noqa: E402

# COMMAND ----------

for comando in setup_uc.comandos_de_criacao():
    print(f"SQL: {comando}")
    spark.sql(comando)

# COMMAND ----------

for pasta in setup_uc.pastas_necessarias():
    os.makedirs(pasta, exist_ok=True)
    print(f"pasta pronta: {pasta}")
