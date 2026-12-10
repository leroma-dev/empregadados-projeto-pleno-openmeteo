"""Testes de smoke da configuracao unica do projeto."""

import re

import pytest

from clima import config


def test_fuso_e_periodo_definidos():
    assert config.FUSO == "America/Sao_Paulo"
    assert config.PERIODO_INICIO == "2025-01-01"
    assert config.PERIODO_FIM == "2025-12-31"


def test_ha_pelo_menos_tres_cidades_com_coordenadas():
    assert len(config.CIDADES) >= 3
    for coords in config.CIDADES.values():
        assert -90 <= coords["latitude"] <= 90
        assert -180 <= coords["longitude"] <= 180


def test_chaves_de_cidade_sao_slugs_minusculos():
    for chave in config.CIDADES:
        assert re.fullmatch(r"[a-z_]+", chave), chave


def test_caminhos_derivam_do_catalogo():
    assert config.TABELA_SILVER == "clima_openmeteo.silver.clima_diario"
    assert config.caminho_landing("curitiba") == (
        "/Volumes/clima_openmeteo/bronze/landing/clima/curitiba"
    )


def test_checkpoint_e_exclusivo_por_cidade():
    assert config.caminho_checkpoint("curitiba") != config.caminho_checkpoint("fortaleza")
    assert config.caminho_checkpoint("curitiba").endswith("/curitiba")


def test_cidade_desconhecida_falha():
    with pytest.raises(ValueError):
        config.caminho_landing("cidade_inexistente")
