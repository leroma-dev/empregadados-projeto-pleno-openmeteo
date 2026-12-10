"""Testes do databricks.yml: estrutura do Job, dependencias, serverless e parametros.

Lê o YAML cru (sem resolver ${var...}). Nao chama a CLI nem o workspace.
"""

import json
import re
from pathlib import Path

import pytest
import yaml

from clima import config

RAIZ = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def bundle():
    with open(RAIZ / "databricks.yml", encoding="utf-8") as arquivo:
        return yaml.safe_load(arquivo)


@pytest.fixture(scope="module")
def job(bundle):
    return bundle["resources"]["jobs"]["clima_openmeteo"]


@pytest.fixture(scope="module")
def tarefas(job):
    return {tarefa["task_key"]: tarefa for tarefa in job["tasks"]}


def _tarefa_interna(tarefa):
    """Tarefa executada por cada iteracao do for_each_task (ou a propria, se nao houver)."""
    return tarefa["for_each_task"]["task"] if "for_each_task" in tarefa else tarefa


def test_job_tem_exatamente_as_cinco_tasks(tarefas):
    assert set(tarefas) == {"setup", "extract", "bronze", "silver", "gold"}


def test_depends_on_segue_a_arquitetura(tarefas):
    assert "depends_on" not in tarefas["setup"]
    assert [d["task_key"] for d in tarefas["extract"]["depends_on"]] == ["setup"]
    assert [d["task_key"] for d in tarefas["bronze"]["depends_on"]] == ["extract"]
    assert [d["task_key"] for d in tarefas["silver"]["depends_on"]] == ["bronze"]
    assert [d["task_key"] for d in tarefas["gold"]["depends_on"]] == ["silver"]


def test_todas_as_tasks_usam_o_ambiente_serverless(job, tarefas):
    chaves_de_ambiente = {ambiente["environment_key"] for ambiente in job["environments"]}
    assert chaves_de_ambiente == {"default"}
    for tarefa in tarefas.values():
        interna = _tarefa_interna(tarefa)
        assert interna["environment_key"] == "default", tarefa["task_key"]
        assert "job_cluster_key" not in interna and "new_cluster" not in interna


def test_ambiente_serverless_tem_versao_definida(job):
    spec = job["environments"][0]["spec"]
    assert str(spec["environment_version"]).isdigit()


def test_bronze_e_silver_iteram_sobre_as_cidades(tarefas):
    for nome in ("bronze", "silver"):
        assert tarefas[nome]["for_each_task"]["inputs"] == "{{job.parameters.cidades}}"


def test_parametros_por_cidade_chegam_ao_notebook(tarefas):
    for nome in ("bronze", "silver"):
        params = _tarefa_interna(tarefas[nome])["notebook_task"]["base_parameters"]
        assert params["cidade"] == "{{input}}"
        assert params["inicio"] == "{{job.parameters.inicio}}"
        assert params["fim"] == "{{job.parameters.fim}}"


def test_silver_roda_em_serie_porque_faz_merge_na_mesma_tabela(tarefas):
    assert tarefas["silver"]["for_each_task"]["concurrency"] == 1


def test_bronze_roda_em_paralelo_com_checkpoint_por_cidade(tarefas):
    concorrencia = tarefas["bronze"]["for_each_task"]["concurrency"]
    assert concorrencia == len(config.CIDADES)


def test_lista_padrao_de_cidades_bate_com_config(bundle):
    padrao = json.loads(bundle["variables"]["cidades"]["default"])
    assert set(padrao) == set(config.CIDADES)


def test_periodo_padrao_bate_com_config(bundle):
    assert bundle["variables"]["inicio"]["default"] == config.PERIODO_INICIO
    assert bundle["variables"]["fim"]["default"] == config.PERIODO_FIM


def test_catalogo_do_bundle_bate_com_config(bundle):
    assert bundle["variables"]["catalogo"]["default"] == config.CATALOGO


def test_notebooks_referenciados_existem(tarefas):
    caminhos = []
    for tarefa in tarefas.values():
        interna = _tarefa_interna(tarefa)
        caminhos.append(interna["notebook_task"]["notebook_path"])
    for caminho in caminhos:
        assert (RAIZ / caminho).is_file(), caminho


def test_target_dev_existe_e_e_o_padrao(bundle):
    dev = bundle["targets"]["dev"]
    assert dev["mode"] == "development"
    assert dev["default"] is True


def test_bundle_nao_contem_perfil_host_ou_segredo(bundle):
    """O perfil da CLI e passado na linha de comando, e credenciais nunca entram no YAML."""
    texto = (RAIZ / "databricks.yml").read_text(encoding="utf-8")
    assert not re.search(r"^\s*(profile|host|token|secret)\s*:", texto, re.MULTILINE)
    assert "dapi" not in texto


def test_setup_e_a_primeira_task_e_roda_o_notebook_de_criacao(tarefas):
    assert tarefas["setup"]["notebook_task"]["notebook_path"] == "./notebooks/00_setup.py"
    assert (RAIZ / "notebooks" / "00_setup.py").is_file()


def test_setup_usa_o_serverless_sem_parametros(tarefas):
    assert tarefas["setup"]["environment_key"] == "default"
    assert "base_parameters" not in tarefas["setup"]["notebook_task"]
