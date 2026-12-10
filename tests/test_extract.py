"""Testes unitarios da extracao: meses, URL, conferencia de dias, retentativa e politica B + C."""

from datetime import datetime, timezone
from urllib.parse import parse_qs, urlparse

import pytest

from clima import extract


def resposta_fake(dias: int, *, variaveis_extras: int = 0) -> dict:
    """Resposta crua no formato da API, com `dias` datas e arrays do mesmo tamanho."""
    diario = {"time": [f"2025-01-{d:02d}" for d in range(1, dias + 1)]}
    for nome in extract.VARIAVEIS_DIARIAS:
        diario[nome] = [1.0] * dias
    for i in range(variaveis_extras):
        diario[f"extra_{i}"] = [0.0] * dias
    return {"latitude": -23.5, "longitude": -46.6, "daily": diario}


# --- dias e meses -------------------------------------------------------------


@pytest.mark.parametrize(
    ("ano", "mes", "esperado"),
    [(2025, 1, 31), (2025, 2, 28), (2024, 2, 29), (2025, 4, 30), (2025, 12, 31)],
)
def test_dias_no_mes(ano, mes, esperado):
    assert extract.dias_no_mes(ano, mes) == esperado


def test_meses_do_periodo_cobrem_o_intervalo_inteiro():
    assert extract.meses_do_periodo("2025-01-15", "2025-03-02") == [
        (2025, 1),
        (2025, 2),
        (2025, 3),
    ]


def test_meses_do_periodo_com_um_unico_dia():
    assert extract.meses_do_periodo("2025-12-31", "2025-12-31") == [(2025, 12)]


def test_meses_do_periodo_atravessa_o_ano():
    assert extract.meses_do_periodo("2025-12-01", "2026-01-31") == [(2025, 12), (2026, 1)]


def test_meses_do_periodo_rejeita_fim_antes_do_inicio():
    with pytest.raises(ValueError):
        extract.meses_do_periodo("2025-03-01", "2025-01-31")


# --- URL ----------------------------------------------------------------------


def test_montar_url_tem_coordenadas_datas_variaveis_e_fuso():
    url = extract.montar_url("sao_paulo", 2025, 2)
    query = parse_qs(urlparse(url).query)

    assert url.startswith(extract.ENDPOINT)
    assert query["latitude"] == ["-23.5505"]
    assert query["longitude"] == ["-46.6333"]
    assert query["start_date"] == ["2025-02-01"]
    assert query["end_date"] == ["2025-02-28"]
    assert query["daily"] == ["temperature_2m_max,temperature_2m_min,precipitation_sum"]
    assert query["timezone"] == ["America/Sao_Paulo"]


def test_montar_url_cidade_desconhecida_falha():
    with pytest.raises(ValueError):
        extract.montar_url("cidade_inexistente", 2025, 1)


# --- conferencia de dias ------------------------------------------------------


def test_conferir_aceita_mes_completo():
    assert extract.conferir_resposta(resposta_fake(31), 2025, 1) == 31


def test_conferir_falha_com_dias_faltando():
    with pytest.raises(extract.ConferenciaError, match="esperados 31, recebidos 30"):
        extract.conferir_resposta(resposta_fake(30), 2025, 1)


def test_conferir_falha_com_arrays_de_tamanhos_diferentes():
    resposta = resposta_fake(31)
    resposta["daily"]["precipitation_sum"] = [0.0] * 30
    with pytest.raises(extract.ConferenciaError, match="tamanhos diferentes"):
        extract.conferir_resposta(resposta, 2025, 1)


def test_conferir_falha_sem_bloco_daily():
    with pytest.raises(extract.ConferenciaError, match="daily"):
        extract.conferir_resposta({"latitude": 0}, 2025, 1)


def test_conferir_falha_com_variavel_ausente():
    resposta = resposta_fake(31)
    del resposta["daily"]["temperature_2m_min"]
    with pytest.raises(extract.ConferenciaError, match="temperature_2m_min"):
        extract.conferir_resposta(resposta, 2025, 1)


def test_conferir_fevereiro_bissexto():
    assert extract.conferir_resposta(resposta_fake(29), 2024, 2) == 29
    with pytest.raises(extract.ConferenciaError):
        extract.conferir_resposta(resposta_fake(28), 2024, 2)


# --- retentativa --------------------------------------------------------------


def test_retentativa_recupera_depois_de_falhas():
    chamadas = []
    esperas = []

    def buscar_instavel(url):
        chamadas.append(url)
        if len(chamadas) < 3:
            raise ConnectionError("queda")
        return {"ok": True}

    resultado = extract.buscar_com_retentativa(
        buscar_instavel, "u", tentativas=3, pausa_base_s=2.0, espera=esperas.append
    )

    assert resultado == {"ok": True}
    assert len(chamadas) == 3
    assert esperas == [2.0, 4.0]  # espera exponencial entre as tentativas


def test_retentativa_esgota_e_falha():
    esperas = []

    def sempre_falha(url):
        raise ConnectionError("fora do ar")

    with pytest.raises(RuntimeError, match="3 tentativas"):
        extract.buscar_com_retentativa(
            sempre_falha, "u", tentativas=3, pausa_base_s=1.0, espera=esperas.append
        )
    assert len(esperas) == 2  # sem espera depois da ultima tentativa


# --- politica B + C -----------------------------------------------------------


@pytest.mark.parametrize(
    ("existe_valido", "reextrair", "deve"),
    [
        (False, False, True),  # primeira extracao
        (True, False, False),  # politica B: pula o que ja existe
        (False, True, True),  # reextracao forcada
        (True, True, True),  # politica C: reextrai mesmo existindo
    ],
)
def test_deve_extrair(existe_valido, reextrair, deve):
    assert extract.deve_extrair(existe_valido, reextrair) is deve


def test_nome_do_arquivo_primeira_extracao_e_versionado_na_reextracao():
    assert extract.nome_arquivo(2025, 3) == "2025-03.json"
    agora = datetime(2026, 12, 10, 15, 30, 5, tzinfo=timezone.utc)
    assert extract.nome_arquivo(2025, 3, agora) == "2025-03__20261210T153005Z.json"


def test_envelope_guarda_resposta_crua_e_metadados():
    agora = datetime(2026, 12, 10, 15, 30, 5, tzinfo=timezone.utc)
    resposta = resposta_fake(31)

    envelope = extract.montar_envelope("sao_paulo", 2025, 1, resposta, agora)

    assert envelope["resposta"] == resposta  # sem transformacao
    assert envelope["extraido_em"] == "2026-12-10T15:30:05Z"
    assert envelope["ano_mes"] == "2025-01"
    assert envelope["dias_esperados"] == 31
    assert envelope["dias_recebidos"] == 31


def test_arquivo_valido_aceita_envelope_correto(tmp_path):
    caminho = tmp_path / "2025-01.json"
    agora = datetime(2026, 12, 10, tzinfo=timezone.utc)
    extract.gravar_envelope(
        str(caminho), extract.montar_envelope("sao_paulo", 2025, 1, resposta_fake(31), agora)
    )
    assert extract.arquivo_valido(str(caminho), 2025, 1) is True


def test_arquivo_valido_rejeita_dias_faltando(tmp_path):
    caminho = tmp_path / "2025-01.json"
    agora = datetime(2026, 12, 10, tzinfo=timezone.utc)
    extract.gravar_envelope(
        str(caminho), extract.montar_envelope("sao_paulo", 2025, 1, resposta_fake(30), agora)
    )
    assert extract.arquivo_valido(str(caminho), 2025, 1) is False


def test_arquivo_valido_rejeita_json_corrompido_e_arquivo_ausente(tmp_path):
    corrompido = tmp_path / "2025-01.json"
    corrompido.write_text("{nao e json", encoding="utf-8")
    assert extract.arquivo_valido(str(corrompido), 2025, 1) is False
    assert extract.arquivo_valido(str(tmp_path / "nao_existe.json"), 2025, 1) is False


def test_gravar_nunca_sobrescreve(tmp_path):
    caminho = str(tmp_path / "2025-01.json")
    agora = datetime(2026, 12, 10, tzinfo=timezone.utc)
    envelope = extract.montar_envelope("sao_paulo", 2025, 1, resposta_fake(31), agora)

    extract.gravar_envelope(caminho, envelope)
    with pytest.raises(FileExistsError):
        extract.gravar_envelope(caminho, envelope)
