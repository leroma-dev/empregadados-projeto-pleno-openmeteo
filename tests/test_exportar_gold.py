"""Testes do exportador Gold -> JSON/CSV (commit 12). Dados sinteticos, sem chamar o Databricks."""

import json
import re
import subprocess
from pathlib import Path

import pytest

from reports import exportar_gold as eg
from reports import gerar_portal as gp

RAIZ = Path(__file__).resolve().parents[1]

# Linhas no formato que a CLI devolve: tudo como texto.
CHUVA_CLI = [
    {"ano": "2025", "cidade": "curitiba", "dias_com_chuva": "13", "mes": "1",
     "precipitacao_total_mm": "246.5"},
    {"ano": "2025", "cidade": "curitiba", "dias_com_chuva": "9", "mes": "2",
     "precipitacao_total_mm": "80"},
]
CALOR_CLI = [
    {"ano": "2025", "cidade": "fortaleza", "dias_acima_35c": "22"},
]


def test_sql_usa_catalogo_tabela_e_ordem_fixas():
    sql = eg.sql_da_tabela("chuva_mensal_por_cidade")
    assert sql.startswith("SELECT ")
    assert "FROM clima_openmeteo.gold.chuva_mensal_por_cidade" in sql
    assert sql.endswith("ORDER BY cidade, ano, mes")


def test_tabela_desconhecida_falha():
    with pytest.raises(KeyError):
        eg.sql_da_tabela("tabela_que_nao_existe")


def test_converter_valor_texto_para_tipos():
    assert eg.converter_valor("2025", int) == 2025
    assert eg.converter_valor("246.5", float) == 246.5
    assert eg.converter_valor("curitiba", str) == "curitiba"
    assert eg.converter_valor(None, float) is None


def test_converter_linhas_falha_sem_coluna():
    with pytest.raises(ValueError):
        eg.converter_linhas([{"ano": "2025"}], {"ano": int, "cidade": str})


def test_exportar_csv_tem_cabecalho_na_ordem_das_colunas():
    linhas = eg.converter_linhas(CALOR_CLI, eg.TABELAS["dias_calor_extremo"]["tipos"])
    csv_texto = eg.exportar_csv(linhas, ["ano", "cidade", "dias_acima_35c"])
    assert csv_texto.splitlines() == ["ano,cidade,dias_acima_35c", "2025,fortaleza,22"]


def test_exportar_tabelas_grava_json_e_csv(tmp_path):
    gravados = eg.exportar_tabelas(
        {"chuva_mensal_por_cidade": CHUVA_CLI, "dias_calor_extremo": CALOR_CLI}, tmp_path
    )
    assert len(gravados) == 4
    dados = json.loads((tmp_path / "chuva_mensal_por_cidade.json").read_text(encoding="utf-8"))
    assert dados[0] == {
        "ano": 2025, "cidade": "curitiba", "dias_com_chuva": 13,
        "mes": 1, "precipitacao_total_mm": 246.5,
    }


def test_saida_consumida_pelo_portal(tmp_path):
    eg.exportar_tabelas(
        {"chuva_mensal_por_cidade": CHUVA_CLI, "dias_calor_extremo": CALOR_CLI}, tmp_path
    )
    chuva, calor = gp.carregar(
        tmp_path / "chuva_mensal_por_cidade.json", tmp_path / "dias_calor_extremo.json"
    )
    paginas = gp.gerar_paginas(chuva, calor)
    assert "326 mm" in paginas["index.html"]
    assert "<b>22</b>" in paginas["index.html"]


def test_chaves_do_exportador_iguais_aos_dados_commitados():
    for tabela in eg.TABELAS:
        commitado = json.loads(
            (RAIZ / "reports" / "dados" / f"{tabela}.json").read_text(encoding="utf-8")
        )
        assert set(commitado[0]) == set(eg.TABELAS[tabela]["tipos"]), tabela


def test_consultar_passa_perfil_explicito_e_propaga_erro(monkeypatch):
    chamadas = []

    def falso_run(comando, **kwargs):
        chamadas.append(comando)
        return subprocess.CompletedProcess(comando, 0, stdout=json.dumps(CALOR_CLI), stderr="")

    monkeypatch.setattr(eg.subprocess, "run", falso_run)
    assert eg.consultar("SELECT 1", "perfil-teste") == CALOR_CLI
    comando = chamadas[0]
    assert comando[comando.index("--profile") + 1] == "perfil-teste"
    assert "--warehouse" not in comando

    def falha(comando, **kwargs):
        return subprocess.CompletedProcess(comando, 1, stdout="", stderr="sem acesso")

    monkeypatch.setattr(eg.subprocess, "run", falha)
    with pytest.raises(RuntimeError, match="sem acesso"):
        eg.consultar("SELECT 1", "perfil-teste")


def test_perfil_e_obrigatorio():
    with pytest.raises(SystemExit):
        eg.main([])


def test_nenhum_identificador_de_workspace_no_codigo():
    codigo = (RAIZ / "reports" / "exportar_gold.py").read_text(encoding="utf-8")
    assert "dapi" not in codigo.lower()
    assert not re.search(r"\b[0-9a-f]{16}\b", codigo)
    assert "https://" not in codigo.replace("https://open-meteo.com", "")
