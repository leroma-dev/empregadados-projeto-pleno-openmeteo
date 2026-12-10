# Databricks notebook source
# MAGIC %md
# MAGIC # 03_silver
# MAGIC Bronze da cidade -> `silver.clima_diario`. Escopo com contagem, dedup por `extraido_em`,
# MAGIC tres regras de DQ e MERGE por `(cidade, data)` que atualiza so quando o valor muda.

# COMMAND ----------

import os
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

_nb = dbutils.notebook.entry_point.getDbutils().notebook().getContext().notebookPath().get()
sys.path.insert(0, "/Workspace" + os.path.dirname(os.path.dirname(_nb)) + "/src")

from clima import config  # noqa: E402
from clima import silver  # noqa: E402

# COMMAND ----------

dbutils.widgets.dropdown("cidade", "sao_paulo", list(config.CIDADES.keys()))
dbutils.widgets.text("inicio", config.PERIODO_INICIO)
dbutils.widgets.text("fim", config.PERIODO_FIM)

cidade = dbutils.widgets.get("cidade")
inicio = dbutils.widgets.get("inicio")
fim = dbutils.widgets.get("fim")
hoje = datetime.now(ZoneInfo(config.FUSO)).date().isoformat()

bronze = spark.table(config.TABELA_BRONZE).where(f"cidade = '{cidade}'")
resultado = silver.transformar(bronze, inicio=inicio, fim=fim, hoje=hoje)

# COMMAND ----------

c = resultado.contagens
print(f"Silver, cidade {cidade}, periodo {inicio}..{fim}, hoje {hoje}")
print(f"  Bronze (dias explodidos):        {c['bronze_linhas']}")
print(f"  Escopo: futuro removido          {c['escopo_futuro']}")
print(f"  Escopo: fora do periodo removido {c['escopo_fora_periodo']}")
print(f"  Escopo: dentro do escopo         {c['escopo_dentro']}")
print(f"  Dedup: versoes antigas removidas {c['dedup_removidas']}")
print("Regras de DQ")
print(f"  1. chave nula ou repetida:          {c['regra1_chave_nula']} nulas, {c['regra1_chave_repetida']} repetidas -> falha o Job se > 0")
print(f"  2. temperatura fora de -40..50 C:   {c['regra2_temperatura_suspeita']} linhas -> ficam com dq_temperatura_suspeita = true")
print(f"  3. temp_min > temp_max:             {c['regra3_min_maior_que_max']} linhas -> saem para clima_quarentena")
print(f"  Origem do MERGE:                    {c['origem']} linhas")

# COMMAND ----------

metricas = silver.gravar(spark, resultado, cidade=cidade)
print(f"MERGE: {metricas['merge_inseridas']} inseridas, {metricas['merge_atualizadas']} atualizadas")
print("Execucao sem mudanca de valores deve mostrar 0 e 0.")
