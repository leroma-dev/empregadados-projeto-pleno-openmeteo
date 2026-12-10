"""Configuracao unica do projeto: cidades, periodo, fuso, catalogo e caminhos.

Todas as camadas leem daqui. Trocar um valor aqui nao exige editar notebooks.
"""

from __future__ import annotations

from typing import Final

# Fuso unico usado em todas as camadas (spec, secao 14).
FUSO: Final[str] = "America/Sao_Paulo"

# Periodo extraido. Datas posteriores ao fim da defasagem da API sao filtradas na Silver.
PERIODO_INICIO: Final[str] = "2025-01-01"
PERIODO_FIM: Final[str] = "2025-12-31"

# Catalogo do Unity Catalog. Vira var.catalogo no databricks.yml.
CATALOGO: Final[str] = "clima_openmeteo"

# Chave = identificador usado em widgets, caminhos e tabelas.
# Valor = latitude e longitude para o parametro da API.
CIDADES: Final[dict[str, dict[str, float]]] = {
    "sao_paulo": {"latitude": -23.5505, "longitude": -46.6333},
    "rio_de_janeiro": {"latitude": -22.9068, "longitude": -43.1729},
    "belo_horizonte": {"latitude": -19.9167, "longitude": -43.9345},
    "curitiba": {"latitude": -25.4284, "longitude": -49.2733},
    "fortaleza": {"latitude": -3.7319, "longitude": -38.5267},
    "campinas_sp": {"latitude": -22.9056, "longitude": -47.0608},
    "manaus_am": {"latitude": -3.1190, "longitude": -60.0217},
}

# Caminhos no Volume (um checkpoint por cidade, nunca compartilhado).
CAMINHO_LANDING: Final[str] = f"/Volumes/{CATALOGO}/bronze/landing/clima"
CAMINHO_CHECKPOINTS: Final[str] = f"/Volumes/{CATALOGO}/bronze/checkpoints/clima"

# Nomes das tabelas por camada.
TABELA_BRONZE: Final[str] = f"{CATALOGO}.bronze.clima_raw"
TABELA_SILVER: Final[str] = f"{CATALOGO}.silver.clima_diario"
TABELA_QUARENTENA: Final[str] = f"{CATALOGO}.silver.clima_quarentena"
TABELA_GOLD_CHUVA: Final[str] = f"{CATALOGO}.gold.chuva_mensal_por_cidade"
TABELA_GOLD_CALOR: Final[str] = f"{CATALOGO}.gold.dias_calor_extremo"


def caminho_landing(cidade: str) -> str:
    """Retorna a pasta da landing de uma cidade. Falha se a cidade nao estiver em CIDADES."""
    _validar_cidade(cidade)
    return f"{CAMINHO_LANDING}/{cidade}"


def caminho_checkpoint(cidade: str) -> str:
    """Retorna o checkpoint exclusivo de uma cidade."""
    _validar_cidade(cidade)
    return f"{CAMINHO_CHECKPOINTS}/{cidade}"


def _validar_cidade(cidade: str) -> None:
    if cidade not in CIDADES:
        raise ValueError(f"Cidade desconhecida: {cidade!r}. Use uma chave de CIDADES.")
