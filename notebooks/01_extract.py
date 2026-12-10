# Databricks notebook source
# MAGIC %md
# MAGIC # 01_extract
# MAGIC Baixa o historico diario da Open-Meteo (archive) para a landing, um JSON por cidade e mes.
# MAGIC Politica B: arquivo valido existente nao e baixado de novo. Politica C (`reextrair = true`): grava snapshot versionado.

# COMMAND ----------

import os
import sys
import time
from datetime import datetime, timezone

# Torna o pacote `clima` (pasta src/) importavel a partir do notebook dentro do repositorio.
_nb = dbutils.notebook.entry_point.getDbutils().notebook().getContext().notebookPath().get()
sys.path.insert(0, "/Workspace" + os.path.dirname(os.path.dirname(_nb)) + "/src")

from clima import config  # noqa: E402
from clima import extract as ex  # noqa: E402
from clima.hashing import hash_arquivo  # noqa: E402

# COMMAND ----------

dbutils.widgets.text("inicio", config.PERIODO_INICIO)
dbutils.widgets.text("fim", config.PERIODO_FIM)
dbutils.widgets.dropdown("reextrair", "false", ["false", "true"])

inicio = dbutils.widgets.get("inicio")
fim = dbutils.widgets.get("fim")
reextrair = dbutils.widgets.get("reextrair") == "true"

meses = ex.meses_do_periodo(inicio, fim)
print(f"Periodo {inicio} a {fim}: {len(meses)} meses, {len(config.CIDADES)} cidades, reextrair={reextrair}")

# COMMAND ----------

for cidade in config.CIDADES:
    pasta = config.caminho_landing(cidade)
    os.makedirs(pasta, exist_ok=True)

    for ano, mes in meses:
        caminho_base = f"{pasta}/{ex.nome_arquivo(ano, mes)}"
        existe = os.path.exists(caminho_base)
        valido = ex.arquivo_valido(caminho_base, ano, mes)

        # Arquivo existente e invalido: nao sobrescrever. Exige correcao manual.
        if existe and not valido and not reextrair:
            raise RuntimeError(f"{caminho_base} existe e nao passa na conferencia. Mover para quarentena antes de reexecutar.")

        if not ex.deve_extrair(existe_valido=valido, reextrair=reextrair):
            print(f"{cidade} {ano}-{mes:02d}: pulado (ja existe e e valido)")
            continue

        esperados = ex.dias_no_mes(ano, mes)
        url = ex.montar_url(cidade, ano, mes)
        resposta = ex.buscar_com_retentativa(ex.buscar_http, url)
        recebidos = ex.conferir_resposta(resposta, ano, mes)  # falha a task se nao bater

        # Politica C: so grava snapshot se o conteudo mudou em relacao ao ultimo gravado.
        if reextrair:
            ultimo = ex.ultimo_snapshot(ex.snapshots_do_mes(pasta, ano, mes))
            if not ex.reextracao_gera_snapshot(resposta, ultimo):
                print(f"{cidade} {ano}-{mes:02d}: reextraido sem mudanca de valores, snapshot nao gravado")
                time.sleep(ex.PAUSA_ENTRE_PEDIDOS_S)
                continue

        agora = datetime.now(timezone.utc)
        destino = f"{pasta}/{ex.nome_arquivo(ano, mes, agora)}" if reextrair else caminho_base
        ex.gravar_envelope(destino, ex.montar_envelope(cidade, ano, mes, resposta, agora))
        print(
            f"{cidade} {ano}-{mes:02d}: dias esperados={esperados} recebidos={recebidos} "
            f"arquivo={os.path.basename(destino)} sha256={hash_arquivo(destino)[:12]}"
        )

        time.sleep(ex.PAUSA_ENTRE_PEDIDOS_S)
