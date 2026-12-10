"""Garante opcoes criticas do Auto Loader no notebook da Bronze."""

from pathlib import Path

NOTEBOOK = Path(__file__).resolve().parents[1] / "notebooks" / "02_bronze.py"


def test_auto_loader_infere_tipos_das_colunas():
    texto = NOTEBOOK.read_text(encoding="utf-8")
    assert '"cloudFiles.inferColumnTypes", "true"' in texto


def test_auto_loader_usa_checkpoint_e_schema_por_cidade():
    texto = NOTEBOOK.read_text(encoding="utf-8")
    assert "config.caminho_checkpoint(cidade)" in texto
    assert '"cloudFiles.schemaLocation", f"{checkpoint}/_schema"' in texto
