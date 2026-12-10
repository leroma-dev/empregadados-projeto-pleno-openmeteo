"""Extracao validada da API Open-Meteo (archive) para a landing.

Regras (spec, secao 4 e politica de reexecucao B + C):
- um arquivo JSON por cidade e por mes, com a resposta crua da API e `extraido_em` (UTC);
- conferencia: `daily.time` com o numero de dias do mes e todos os arrays de `daily` com o mesmo tamanho;
- politica B: arquivo valido ja existente nao e baixado de novo;
- politica C: reextracao grava snapshot versionado, nunca sobrescreve.

Este modulo nao depende de Spark. A chamada HTTP e injetada, o que permite testar tudo localmente.
"""

from __future__ import annotations

import calendar
import json
import os
import time
from collections.abc import Callable
from datetime import datetime
from typing import Any
from urllib.parse import urlencode

import requests

from clima import config
from clima.hashing import hash_canonico

ENDPOINT = "https://archive-api.open-meteo.com/v1/archive"
VARIAVEIS_DIARIAS = ("temperature_2m_max", "temperature_2m_min", "precipitation_sum")

# Retentativa limitada e pausa entre pedidos (spec, secao 4, regra 5).
TENTATIVAS_MAX = 3
PAUSA_ENTRE_PEDIDOS_S = 1.0
PAUSA_BASE_RETENTATIVA_S = 2.0
TIMEOUT_HTTP_S = 30


class ConferenciaError(Exception):
    """A resposta da API nao bate com o numero de dias esperado."""


def dias_no_mes(ano: int, mes: int) -> int:
    return calendar.monthrange(ano, mes)[1]


def meses_do_periodo(inicio: str, fim: str) -> list[tuple[int, int]]:
    """Lista (ano, mes) de todos os meses que cobrem [inicio, fim].

    A extracao sempre baixa o mes inteiro, para que o arquivo seja completo e a
    conferencia de dias seja sempre de mes cheio. O recorte exato do periodo
    acontece na Silver, e as contagens de escopo vao para o README.
    """
    ano_i, mes_i = int(inicio[:4]), int(inicio[5:7])
    ano_f, mes_f = int(fim[:4]), int(fim[5:7])
    if (ano_f, mes_f) < (ano_i, mes_i):
        raise ValueError(f"fim ({fim}) anterior ao inicio ({inicio})")
    meses: list[tuple[int, int]] = []
    ano, mes = ano_i, mes_i
    while (ano, mes) <= (ano_f, mes_f):
        meses.append((ano, mes))
        mes += 1
        if mes == 13:
            mes, ano = 1, ano + 1
    return meses


def montar_url(cidade: str, ano: int, mes: int) -> str:
    if cidade not in config.CIDADES:
        raise ValueError(f"Cidade desconhecida: {cidade!r}")
    coords = config.CIDADES[cidade]
    ultimo_dia = dias_no_mes(ano, mes)
    params = {
        "latitude": coords["latitude"],
        "longitude": coords["longitude"],
        "start_date": f"{ano:04d}-{mes:02d}-01",
        "end_date": f"{ano:04d}-{mes:02d}-{ultimo_dia:02d}",
        "daily": ",".join(VARIAVEIS_DIARIAS),
        "timezone": config.FUSO,
    }
    return f"{ENDPOINT}?{urlencode(params, safe=',/')}"


def conferir_resposta(resposta: dict[str, Any], ano: int, mes: int) -> int:
    """Confere a resposta crua contra o mes pedido. Retorna o numero de dias recebidos.

    Falha com ConferenciaError se faltar bloco `daily`, faltar variavel, o numero de
    datas nao bater com o mes, ou os arrays de `daily` tiverem tamanhos diferentes.
    """
    daily = resposta.get("daily")
    if not isinstance(daily, dict) or "time" not in daily:
        raise ConferenciaError("resposta sem bloco daily.time")

    for variavel in VARIAVEIS_DIARIAS:
        if variavel not in daily:
            raise ConferenciaError(f"variavel ausente em daily: {variavel}")

    arrays = {chave: valor for chave, valor in daily.items() if isinstance(valor, list)}
    tamanhos = {chave: len(valor) for chave, valor in arrays.items()}
    if len(set(tamanhos.values())) != 1:
        raise ConferenciaError(f"arrays de daily com tamanhos diferentes: {tamanhos}")

    recebidos = len(daily["time"])
    esperados = dias_no_mes(ano, mes)
    if recebidos != esperados:
        raise ConferenciaError(
            f"dias esperados {esperados}, recebidos {recebidos} em {ano:04d}-{mes:02d}"
        )
    return recebidos


def buscar_http(url: str) -> dict[str, Any]:
    """Faz a chamada HTTP real. A API devolve `error: true` em erros de parametro."""
    resposta = requests.get(url, timeout=TIMEOUT_HTTP_S)
    resposta.raise_for_status()
    dados = resposta.json()
    if dados.get("error"):
        raise RuntimeError(f"API recusou o pedido: {dados.get('reason', 'sem motivo')}")
    return dados


def buscar_com_retentativa(
    buscar: Callable[[str], dict[str, Any]],
    url: str,
    tentativas: int = TENTATIVAS_MAX,
    pausa_base_s: float = PAUSA_BASE_RETENTATIVA_S,
    espera: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Tenta `buscar` ate `tentativas` vezes, com espera exponencial entre elas."""
    ultimo_erro: Exception | None = None
    for numero in range(1, tentativas + 1):
        try:
            return buscar(url)
        except Exception as erro:  # noqa: BLE001 - qualquer falha de rede ou API conta como tentativa
            ultimo_erro = erro
            if numero < tentativas:
                espera(pausa_base_s * (2 ** (numero - 1)))
    raise RuntimeError(f"falhou apos {tentativas} tentativas: {ultimo_erro}") from ultimo_erro


def nome_arquivo(ano: int, mes: int, extraido_em: datetime | None = None) -> str:
    """`<ano>-<mes>.json` na primeira extracao; `<ano>-<mes>__<extraido_em>.json` na reextracao."""
    base = f"{ano:04d}-{mes:02d}"
    if extraido_em is None:
        return f"{base}.json"
    return f"{base}__{extraido_em:%Y%m%dT%H%M%SZ}.json"


def deve_extrair(existe_valido: bool, reextrair: bool) -> bool:
    """Politica B + C: pula se ja existe um arquivo valido, a menos que reextrair seja pedido."""
    return reextrair or not existe_valido


def montar_envelope(
    cidade: str,
    ano: int,
    mes: int,
    resposta: dict[str, Any],
    extraido_em: datetime,
) -> dict[str, Any]:
    """Envelope gravado na landing: resposta crua mais metadados e hash do conteudo."""
    return {
        "cidade": cidade,
        "ano_mes": f"{ano:04d}-{mes:02d}",
        "fonte": ENDPOINT,
        "extraido_em": extraido_em.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "dias_esperados": dias_no_mes(ano, mes),
        "dias_recebidos": len(resposta["daily"]["time"]),
        "sha256_resposta": hash_canonico(resposta),
        "resposta": resposta,
    }


def arquivo_integro(envelope: dict[str, Any]) -> bool:
    """True se o hash guardado bate com o conteudo atual da resposta."""
    return envelope.get("sha256_resposta") == hash_canonico(envelope["resposta"])


def ler_envelope(caminho: str) -> dict[str, Any]:
    with open(caminho, encoding="utf-8") as arquivo:
        return json.load(arquivo)


def arquivo_valido(caminho: str, ano: int, mes: int) -> bool:
    """True se o arquivo existe, passa na conferencia de dias e o hash confere."""
    if not os.path.exists(caminho):
        return False
    try:
        envelope = ler_envelope(caminho)
        conferir_resposta(envelope["resposta"], ano, mes)
        return arquivo_integro(envelope)
    except (OSError, ValueError, KeyError, TypeError, ConferenciaError):
        return False


def snapshots_do_mes(pasta: str, ano: int, mes: int) -> list[str]:
    """Caminhos de todos os snapshots de um mes: `<ano>-<mes>.json` e `<ano>-<mes>__*.json`."""
    if not os.path.isdir(pasta):
        return []
    base = f"{ano:04d}-{mes:02d}"
    nomes = [
        nome
        for nome in os.listdir(pasta)
        if nome.endswith(".json") and (nome == f"{base}.json" or nome.startswith(f"{base}__"))
    ]
    return sorted(os.path.join(pasta, nome) for nome in nomes)


def ultimo_snapshot(caminhos: list[str]) -> dict[str, Any] | None:
    """Envelope com o maior `extraido_em` entre os caminhos. None se a lista estiver vazia."""
    envelopes = [ler_envelope(caminho) for caminho in caminhos]
    if not envelopes:
        return None
    return max(envelopes, key=lambda envelope: envelope["extraido_em"])


def reextracao_gera_snapshot(resposta: dict[str, Any], ultimo: dict[str, Any] | None) -> bool:
    """Politica C: so grava snapshot novo se o conteudo mudou em relacao ao ultimo.

    Compara apenas com o ultimo snapshot. Se um valor antigo voltar, ele e gravado,
    porque o historico mais recente ja e outro.
    """
    if ultimo is None:
        return True
    return ultimo["sha256_resposta"] != hash_canonico(resposta)


def gravar_envelope(caminho: str, envelope: dict[str, Any]) -> None:
    """Grava em modo exclusivo: falha se o arquivo ja existir. Nunca sobrescreve."""
    os.makedirs(os.path.dirname(caminho), exist_ok=True)
    with open(caminho, "x", encoding="utf-8") as arquivo:
        json.dump(envelope, arquivo, ensure_ascii=False)
