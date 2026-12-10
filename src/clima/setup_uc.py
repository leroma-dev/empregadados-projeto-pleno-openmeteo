"""Criacao idempotente da infraestrutura do Unity Catalog (task `setup` do Job).

Cria o catalogo, os schemas, os volumes e as pastas de landing e checkpoints,
somente se ainda nao existirem. Rodar de novo nao altera nada.

Este modulo nao fala com o Databricks: so monta os comandos. O notebook
`notebooks/00_setup.py` executa os comandos no Spark.
"""

from __future__ import annotations

from clima import config

SCHEMAS: tuple[str, ...] = ("bronze", "silver", "gold")
# (schema, volume): landing e checkpoints ficam no schema bronze.
VOLUMES: tuple[tuple[str, str], ...] = (("bronze", "landing"), ("bronze", "checkpoints"))


def comandos_de_criacao(catalogo: str = config.CATALOGO) -> list[str]:
    """SQL, na ordem de dependencia, para criar o que falta. Todos usam IF NOT EXISTS."""
    comandos = [f"CREATE CATALOG IF NOT EXISTS {catalogo}"]
    comandos += [f"CREATE SCHEMA IF NOT EXISTS {catalogo}.{schema}" for schema in SCHEMAS]
    comandos += [
        f"CREATE VOLUME IF NOT EXISTS {catalogo}.{schema}.{volume}"
        for schema, volume in VOLUMES
    ]
    return comandos


def pastas_necessarias() -> list[str]:
    """Pastas dentro dos volumes que o pipeline usa. Auto Loader cria as subpastas por cidade."""
    return [config.CAMINHO_LANDING, config.CAMINHO_CHECKPOINTS]
