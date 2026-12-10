"""Exporta as tabelas Gold do Databricks para JSON e CSV, para o portal consumir.

Entrada: tabelas clima_openmeteo.gold.* (consultadas pela CLI do Databricks)
Saida:   reports/dados/<tabela>.json e reports/dados/<tabela>.csv

O perfil da CLI e obrigatorio (--profile): nunca deixamos a CLI escolher um.
O SQL warehouse vem de DATABRICKS_WAREHOUSE_ID, se definido; senao a CLI detecta um.
Nenhum identificador de workspace fica gravado neste arquivo.

Uso:  python reports/exportar_gold.py --profile <perfil> [--saida reports/dados]
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import subprocess
from pathlib import Path
from typing import Any

RAIZ = Path(__file__).resolve().parent
PASTA_DADOS = RAIZ / "dados"
CATALOGO = "clima_openmeteo"

# Tabela Gold -> (ordem, tipos das colunas). Os tipos guiam a conversao dos valores,
# que a CLI devolve sempre como texto.
TABELAS: dict[str, dict[str, Any]] = {
    "chuva_mensal_por_cidade": {
        "ordem": "cidade, ano, mes",
        "tipos": {
            "ano": int,
            "cidade": str,
            "dias_com_chuva": int,
            "mes": int,
            "precipitacao_total_mm": float,
        },
    },
    "dias_calor_extremo": {
        "ordem": "cidade, ano",
        "tipos": {
            "ano": int,
            "cidade": str,
            "dias_acima_35c": int,
        },
    },
}


def sql_da_tabela(tabela: str) -> str:
    """SELECT das colunas conhecidas, na ordem fixa definida em TABELAS."""
    if tabela not in TABELAS:
        raise KeyError(f"tabela desconhecida: {tabela}")
    spec = TABELAS[tabela]
    colunas = ", ".join(sorted(spec["tipos"]))
    return (
        f"SELECT {colunas} FROM {CATALOGO}.gold.{tabela} "
        f"ORDER BY {spec['ordem']}"
    )


def converter_valor(valor: Any, tipo: type) -> Any:
    """Converte o texto devolvido pela CLI para o tipo da coluna. None continua None."""
    if valor is None:
        return None
    if tipo is str:
        return str(valor)
    if tipo is int:
        return int(float(valor)) if isinstance(valor, str) and "." in valor else int(valor)
    if tipo is float:
        return float(valor)
    raise TypeError(f"tipo nao suportado: {tipo}")


def converter_linhas(linhas: list[dict[str, Any]], tipos: dict[str, type]) -> list[dict[str, Any]]:
    """Aplica os tipos a cada linha. Falha se faltar coluna esperada."""
    convertidas = []
    for numero, linha in enumerate(linhas, start=1):
        faltando = set(tipos) - set(linha)
        if faltando:
            raise ValueError(f"linha {numero} sem colunas: {sorted(faltando)}")
        convertidas.append({c: converter_valor(linha[c], t) for c, t in sorted(tipos.items())})
    return convertidas


def exportar_json(linhas: list[dict[str, Any]]) -> str:
    return json.dumps(linhas, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def exportar_csv(linhas: list[dict[str, Any]], colunas: list[str]) -> str:
    buffer = io.StringIO()
    escritor = csv.DictWriter(buffer, fieldnames=colunas, lineterminator="\n")
    escritor.writeheader()
    escritor.writerows(linhas)
    return buffer.getvalue()


def consultar(sql: str, perfil: str) -> list[dict[str, Any]]:
    """Roda o SQL pela CLI com o perfil informado e devolve as linhas em JSON."""
    comando = [
        "databricks", "experimental", "aitools", "tools", "query",
        "--output", "json", "--profile", perfil, sql,
    ]
    resultado = subprocess.run(comando, capture_output=True, text=True, check=False)
    if resultado.returncode != 0:
        raise RuntimeError(f"consulta falhou: {resultado.stderr.strip() or resultado.stdout.strip()}")
    return json.loads(resultado.stdout)


def exportar_tabelas(
    linhas_por_tabela: dict[str, list[dict[str, Any]]], pasta: Path
) -> list[Path]:
    """Converte e grava JSON e CSV de cada tabela. Devolve os caminhos gravados."""
    pasta.mkdir(parents=True, exist_ok=True)
    gravados = []
    for tabela, linhas in linhas_por_tabela.items():
        tipos = TABELAS[tabela]["tipos"]
        convertidas = converter_linhas(linhas, tipos)
        colunas = sorted(tipos)
        caminho_json = pasta / f"{tabela}.json"
        caminho_csv = pasta / f"{tabela}.csv"
        caminho_json.write_text(exportar_json(convertidas), encoding="utf-8")
        caminho_csv.write_text(exportar_csv(convertidas, colunas), encoding="utf-8")
        gravados += [caminho_json, caminho_csv]
    return gravados


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", required=True, help="perfil da CLI do Databricks (obrigatorio)")
    parser.add_argument("--saida", default=str(PASTA_DADOS), help="pasta de saida")
    args = parser.parse_args(argv)
    linhas_por_tabela = {t: consultar(sql_da_tabela(t), args.profile) for t in TABELAS}
    for caminho in exportar_tabelas(linhas_por_tabela, Path(args.saida)):
        print(f"exportado: {caminho}")


if __name__ == "__main__":
    main()
