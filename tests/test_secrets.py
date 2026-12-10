"""Varredura de segredos no repositorio (commit 14).

Garante que nenhum token, chave privada ou warehouse_id real esta versionado,
nem no working tree nem no historico do git. Usa apenas padroes e nunca grava valores.
"""

import re
import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
ESTE_ARQUIVO = Path(__file__).resolve()

# Padroes de credenciais conhecidas. Nao contem nenhum valor real.
PADROES = {
    "token do Databricks": re.compile(r"dapi[0-9a-f]{32}"),
    "chave privada": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "chave de acesso AWS": re.compile(r"AKIA[0-9A-Z]{16}"),
    "token do GitHub": re.compile(r"gh[pousr]_[A-Za-z0-9]{36,}"),
    "senha atribuida": re.compile(r"(?i)(password|passwd|senha)\s*[:=]\s*['\"][^'\"\s]{6,}['\"]"),
    "host do Databricks": re.compile(r"https://[a-z0-9.-]+\.cloud\.databricks\.com"),
}

# warehouse_id precisa ser um valor sintetico: vazio, placeholder ou todos zeros.
WAREHOUSE = re.compile(r"(?i)warehouse[_-]?id\s*[:=]\s*['\"]?([^\s'\"#,]*)")
WAREHOUSE_SINTETICO = re.compile(r"^(<[^>]+>|0+|x+|exemplo.*|\$\{[^}]+\}|)$", re.I)


def arquivos_versionados() -> list[Path]:
    saida = subprocess.run(
        ["git", "ls-files"], cwd=RAIZ, capture_output=True, text=True, check=True
    ).stdout
    return [RAIZ / linha for linha in saida.splitlines() if linha and (RAIZ / linha).is_file()]


def _texto(caminho: Path) -> str:
    return caminho.read_bytes().decode("utf-8", errors="ignore")


def test_nenhum_padrao_de_credencial_no_working_tree():
    achados = []
    for caminho in arquivos_versionados():
        if caminho.resolve() == ESTE_ARQUIVO:
            continue
        texto = _texto(caminho)
        for nome, padrao in PADROES.items():
            if padrao.search(texto):
                achados.append(f"{caminho.relative_to(RAIZ)}: {nome}")
    assert not achados, "credenciais versionadas:\n" + "\n".join(achados)


def test_warehouse_id_e_sintetico_onde_aparece():
    achados = []
    for caminho in arquivos_versionados():
        if caminho.resolve() == ESTE_ARQUIVO:
            continue
        for numero, linha in enumerate(_texto(caminho).splitlines(), start=1):
            for valor in WAREHOUSE.findall(linha):
                if not WAREHOUSE_SINTETICO.match(valor):
                    achados.append(f"{caminho.relative_to(RAIZ)}:{numero}")
    assert not achados, "warehouse_id real encontrado em: " + ", ".join(achados)


def test_historico_do_git_nao_tem_credenciais():
    # Exclui este arquivo: ele contem exemplos sinteticos dos padroes de proposito.
    historico = subprocess.run(
        ["git", "log", "--all", "-p", "--no-color", "--", ".", f":(exclude){ESTE_ARQUIVO.relative_to(RAIZ).as_posix()}"],
        cwd=RAIZ, capture_output=True, text=True, check=True,
    ).stdout
    achados = [
        nome
        for nome, padrao in PADROES.items()
        if nome != "host do Databricks" and padrao.search(historico)
    ]
    assert not achados, "credenciais no historico do git: " + ", ".join(achados)


def test_gitignore_protege_arquivos_de_credencial():
    regras = {l.strip() for l in (RAIZ / ".gitignore").read_text(encoding="utf-8").splitlines()}
    for esperado in [".databrickscfg", ".databricks/", ".env", "*.token", "*.pem", "*.key"]:
        assert esperado in regras, esperado


@pytest.mark.parametrize("valor", ["<WAREHOUSE_ID>", "0000000000000000", "", "${var.warehouse_id}"])
def test_valores_sinteticos_sao_aceitos(valor):
    assert WAREHOUSE_SINTETICO.match(valor)


@pytest.mark.parametrize("valor", ["be5c8dda66a86358", "abc123def456"])
def test_valores_reais_sao_rejeitados(valor):
    assert not WAREHOUSE_SINTETICO.match(valor)


def test_padroes_detectam_exemplos_sinteticos():
    """Prova que a varredura nao passa por falta de padrao: exemplos fabricados devem ser pegos."""
    exemplos = {
        "token do Databricks": "dapi" + "0" * 32,
        "chave privada": "-----BEGIN RSA PRIVATE KEY-----",
        "chave de acesso AWS": "AKIA" + "A" * 16,
        "senha atribuida": 'password = "abcdef123"',
        "host do Databricks": "https://adb-1.cloud.databricks.com",
    }
    for nome, texto in exemplos.items():
        assert PADROES[nome].search(texto), nome
