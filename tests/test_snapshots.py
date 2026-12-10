"""Testes de imutabilidade, integridade e politica de reextracao dos snapshots."""

import json
from datetime import datetime, timezone

import pytest

from clima import extract
from clima.hashing import hash_canonico

AGORA = datetime(2026, 12, 10, 15, 30, 5, tzinfo=timezone.utc)


def resposta(valor_precipitacao: float = 1.0) -> dict:
    dias = 31
    return {
        "daily": {
            "time": [f"2025-01-{d:02d}" for d in range(1, dias + 1)],
            "temperature_2m_max": [30.0] * dias,
            "temperature_2m_min": [20.0] * dias,
            "precipitation_sum": [valor_precipitacao] * dias,
        }
    }


def envelope(valor: float = 1.0, quando: datetime = AGORA) -> dict:
    return extract.montar_envelope("sao_paulo", 2025, 1, resposta(valor), quando)


def gravar(pasta, nome: str, env: dict) -> str:
    caminho = str(pasta / nome)
    extract.gravar_envelope(caminho, env)
    return caminho


# --- hash do conteudo ---------------------------------------------------------


def test_envelope_guarda_hash_da_resposta():
    env = envelope()
    assert env["sha256_resposta"] == hash_canonico(env["resposta"])
    assert extract.arquivo_integro(env) is True


def test_integridade_detecta_valor_alterado():
    env = envelope(1.0)
    env["resposta"]["daily"]["precipitation_sum"][0] = 99.0
    assert extract.arquivo_integro(env) is False


def test_arquivo_valido_rejeita_arquivo_adulterado_em_disco(tmp_path):
    caminho = gravar(tmp_path, "2025-01.json", envelope())
    with open(caminho, encoding="utf-8") as arquivo:
        dados = json.load(arquivo)
    dados["resposta"]["daily"]["precipitation_sum"][5] = 500.0
    with open(caminho, "w", encoding="utf-8") as arquivo:
        json.dump(dados, arquivo)

    assert extract.arquivo_valido(caminho, 2025, 1) is False


def test_arquivo_valido_aceita_arquivo_integro(tmp_path):
    caminho = gravar(tmp_path, "2025-01.json", envelope())
    assert extract.arquivo_valido(caminho, 2025, 1) is True


# --- imutabilidade ------------------------------------------------------------


def test_gravar_nao_sobrescreve_e_preserva_o_conteudo_original(tmp_path):
    caminho = gravar(tmp_path, "2025-01.json", envelope(1.0))
    original = open(caminho, "rb").read()

    with pytest.raises(FileExistsError):
        extract.gravar_envelope(caminho, envelope(2.0))

    assert open(caminho, "rb").read() == original


def test_snapshot_versionado_nao_colide_com_o_arquivo_base(tmp_path):
    base = gravar(tmp_path, "2025-01.json", envelope(1.0))
    versao = gravar(
        tmp_path,
        extract.nome_arquivo(2025, 1, AGORA),
        envelope(2.0, AGORA),
    )
    assert base != versao
    assert (tmp_path / "2025-01.json").exists()
    assert (tmp_path / "2025-01__20261210T153005Z.json").exists()


# --- listagem e ultimo snapshot ----------------------------------------------


def test_snapshots_do_mes_lista_base_e_versionados_do_mes_certo(tmp_path):
    gravar(tmp_path, "2025-01.json", envelope())
    gravar(tmp_path, "2025-01__20261210T153005Z.json", envelope(2.0))
    gravar(tmp_path, "2025-02.json", envelope())
    (tmp_path / "anotacao.txt").write_text("ignorar", encoding="utf-8")

    encontrados = extract.snapshots_do_mes(str(tmp_path), 2025, 1)

    nomes = [caminho.rsplit("/", 1)[-1] for caminho in encontrados]
    assert nomes == ["2025-01.json", "2025-01__20261210T153005Z.json"]


def test_snapshots_do_mes_com_pasta_inexistente_retorna_lista_vazia(tmp_path):
    assert extract.snapshots_do_mes(str(tmp_path / "nao_existe"), 2025, 1) == []


def test_ultimo_snapshot_escolhe_o_de_maior_extraido_em(tmp_path):
    antigo = gravar(tmp_path, "2025-01.json", envelope(1.0, datetime(2026, 1, 1, tzinfo=timezone.utc)))
    novo = gravar(
        tmp_path,
        "2025-01__20261210T153005Z.json",
        envelope(2.0, datetime(2026, 12, 10, tzinfo=timezone.utc)),
    )
    ultimo = extract.ultimo_snapshot([novo, antigo])
    assert ultimo["extraido_em"] == "2026-12-10T00:00:00Z"


def test_ultimo_snapshot_sem_arquivos_retorna_none():
    assert extract.ultimo_snapshot([]) is None


# --- politica C: so grava snapshot com mudanca --------------------------------


def test_reextracao_sem_mudanca_nao_grava_novo_snapshot(tmp_path):
    gravar(tmp_path, "2025-01.json", envelope(1.0))
    ultimo = extract.ultimo_snapshot(extract.snapshots_do_mes(str(tmp_path), 2025, 1))

    assert extract.reextracao_gera_snapshot(resposta(1.0), ultimo) is False


def test_reextracao_com_mudanca_grava_novo_snapshot(tmp_path):
    gravar(tmp_path, "2025-01.json", envelope(1.0))
    ultimo = extract.ultimo_snapshot(extract.snapshots_do_mes(str(tmp_path), 2025, 1))

    assert extract.reextracao_gera_snapshot(resposta(1.5), ultimo) is True


def test_reextracao_sem_nenhum_snapshot_grava(tmp_path):
    assert extract.reextracao_gera_snapshot(resposta(1.0), None) is True


def test_valor_antigo_que_volta_e_gravado_porque_o_ultimo_e_outro(tmp_path):
    gravar(tmp_path, "2025-01.json", envelope(1.0, datetime(2026, 1, 1, tzinfo=timezone.utc)))
    gravar(
        tmp_path,
        "2025-01__20261210T000000Z.json",
        envelope(2.0, datetime(2026, 12, 10, tzinfo=timezone.utc)),
    )
    ultimo = extract.ultimo_snapshot(extract.snapshots_do_mes(str(tmp_path), 2025, 1))

    # Voltar ao valor 1.0 difere do ultimo (2.0), entao deve gravar.
    assert extract.reextracao_gera_snapshot(resposta(1.0), ultimo) is True
