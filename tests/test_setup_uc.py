"""Testes da criacao idempotente do Unity Catalog (commit de setup). Sem Spark e sem workspace."""

from pathlib import Path

from clima import config, setup_uc

RAIZ = Path(__file__).resolve().parents[1]


def test_comandos_criam_catalogo_antes_de_schemas_e_volumes():
    comandos = setup_uc.comandos_de_criacao()
    assert comandos[0] == f"CREATE CATALOG IF NOT EXISTS {config.CATALOGO}"
    indices = {
        "schema": [i for i, c in enumerate(comandos) if "CREATE SCHEMA" in c],
        "volume": [i for i, c in enumerate(comandos) if "CREATE VOLUME" in c],
    }
    assert max(indices["schema"]) < min(indices["volume"])


def test_todos_os_comandos_sao_idempotentes():
    for comando in setup_uc.comandos_de_criacao():
        assert "IF NOT EXISTS" in comando, comando


def test_schemas_e_volumes_batem_com_os_caminhos_do_config():
    comandos = " ".join(setup_uc.comandos_de_criacao())
    for schema in ("bronze", "silver", "gold"):
        assert f"{config.CATALOGO}.{schema}" in comandos
    assert f"{config.CATALOGO}.bronze.landing" in comandos
    assert f"{config.CATALOGO}.bronze.checkpoints" in comandos
    assert config.CAMINHO_LANDING.startswith(f"/Volumes/{config.CATALOGO}/bronze/landing/")
    assert config.CAMINHO_CHECKPOINTS.startswith(f"/Volumes/{config.CATALOGO}/bronze/checkpoints/")


def test_pastas_necessarias_sao_landing_e_checkpoints():
    assert setup_uc.pastas_necessarias() == [config.CAMINHO_LANDING, config.CAMINHO_CHECKPOINTS]


def test_catalogo_pode_ser_outro_sem_mudar_a_logica():
    comandos = setup_uc.comandos_de_criacao("outro_catalogo")
    assert comandos[0] == "CREATE CATALOG IF NOT EXISTS outro_catalogo"
    assert all("clima_openmeteo" not in c for c in comandos)


def test_notebook_de_setup_usa_o_modulo_e_nao_tem_segredos():
    codigo = (RAIZ / "notebooks" / "00_setup.py").read_text(encoding="utf-8")
    assert "setup_uc.comandos_de_criacao()" in codigo
    assert "setup_uc.pastas_necessarias()" in codigo
    assert "dapi" not in codigo.lower()
