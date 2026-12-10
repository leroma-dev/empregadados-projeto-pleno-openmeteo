"""Hashes SHA-256 para os snapshots da landing.

- `hash_canonico` identifica o conteudo da resposta da API. Nao depende da ordem das chaves
  nem da formatacao, entao a mesma resposta sempre gera o mesmo hash.
- `hash_arquivo` identifica os bytes exatos do arquivo gravado na landing.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

_TAMANHO_BLOCO = 1 << 20  # 1 MiB


def hash_canonico(obj: Any) -> str:
    """SHA-256 de um objeto JSON serializado de forma canonica."""
    texto = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


def hash_arquivo(caminho: str) -> str:
    """SHA-256 dos bytes de um arquivo, lido em blocos."""
    sha = hashlib.sha256()
    with open(caminho, "rb") as arquivo:
        for bloco in iter(lambda: arquivo.read(_TAMANHO_BLOCO), b""):
            sha.update(bloco)
    return sha.hexdigest()
