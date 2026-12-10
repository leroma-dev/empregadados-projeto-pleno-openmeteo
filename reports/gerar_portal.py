"""Gera o portal HTML estatico em pt-BR a partir das tabelas Gold exportadas.

Entrada: reports/dados/chuva_mensal_por_cidade.json e reports/dados/dias_calor_extremo.json
Saida:   index.html, chuva.html e calor.html (sem recursos externos, sem anuncios)

Uso:  python reports/gerar_portal.py --saida reports/_out
"""

from __future__ import annotations

import argparse
import html
import json
from pathlib import Path
from typing import Any

RAIZ = Path(__file__).resolve().parent
PASTA_DADOS = RAIZ / "dados"

NOMES_CIDADES = {
    "sao_paulo": "São Paulo (SP)",
    "rio_de_janeiro": "Rio de Janeiro (RJ)",
    "belo_horizonte": "Belo Horizonte (MG)",
    "curitiba": "Curitiba (PR)",
    "fortaleza": "Fortaleza (CE)",
    "campinas_sp": "Campinas (SP)",
    "manaus_am": "Manaus (AM)",
}

MESES = [
    "jan", "fev", "mar", "abr", "mai", "jun",
    "jul", "ago", "set", "out", "nov", "dez",
]

ATRIBUICAO = (
    'Dados: <a href="https://open-meteo.com/">Open-Meteo</a>, historical weather API, '
    'licenciados sob <a href="https://creativecommons.org/licenses/by/4.0/deed.pt-BR">'
    "CC BY 4.0</a>. Os valores foram reprocessados neste projeto. "
    "Projeto educacional e de portfólio, sem anúncios e sem fins comerciais."
)


def nome_cidade(chave: str) -> str:
    return NOMES_CIDADES.get(chave, chave)


def formatar(valor: float, casas: int = 1) -> str:
    """Numero no formato brasileiro: 1.234,5."""
    texto = f"{valor:,.{casas}f}"
    return texto.replace(",", "X").replace(".", ",").replace("X", ".")


def carregar(caminho_chuva: Path, caminho_calor: Path) -> tuple[list[dict], list[dict]]:
    chuva = json.loads(caminho_chuva.read_text(encoding="utf-8"))
    calor = json.loads(caminho_calor.read_text(encoding="utf-8"))
    for linha in chuva:
        linha["ano"] = int(linha["ano"])
        linha["mes"] = int(linha["mes"])
        linha["precipitacao_total_mm"] = float(linha["precipitacao_total_mm"])
        linha["dias_com_chuva"] = int(linha["dias_com_chuva"])
    for linha in calor:
        linha["ano"] = int(linha["ano"])
        linha["dias_acima_35c"] = int(linha["dias_acima_35c"])
    return chuva, calor


def _json_seguro(dados: Any) -> str:
    """JSON dentro de <script> sem permitir fechar a tag."""
    return json.dumps(dados, ensure_ascii=False).replace("</", "<\\/")


def _pagina(titulo: str, corpo: str, script: str = "") -> str:
    return f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(titulo)}</title>
<style>{CSS}</style>
</head>
<body>
<header>
  <nav><a href="index.html">Início</a> · <a href="chuva.html">Chuva mensal</a> · <a href="calor.html">Dias acima de 35 °C</a></nav>
  <h1>{html.escape(titulo)}</h1>
</header>
<main>
{corpo}
</main>
<footer>
  <p>{ATRIBUICAO}</p>
  <p>Pipeline: Databricks (Auto Loader, Delta Lake, Unity Catalog). Código sob MIT.</p>
</footer>
{script}
</body>
</html>
"""


CSS = """
body{font-family:system-ui,sans-serif;margin:0;color:#1d2330;background:#f7f8fa;line-height:1.5}
header,main,footer{max-width:960px;margin:0 auto;padding:16px 20px}
nav{font-size:14px} nav a{color:#1f5fa8}
h1{font-size:26px;margin:8px 0 4px}
h2{font-size:19px;margin-top:28px}
.cartoes{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px}
.cartao{background:#fff;border:1px solid #dde1e8;border-radius:8px;padding:12px 14px}
.cartao b{display:block;font-size:20px}
table{border-collapse:collapse;width:100%;background:#fff;font-size:14px}
th,td{border-bottom:1px solid #e6e9ef;padding:6px 8px;text-align:right}
th:first-child,td:first-child{text-align:left}
th{background:#eef2f7}
.controles{margin:12px 0}
select{font-size:15px;padding:4px 8px}
svg{width:100%;height:auto;background:#fff;border:1px solid #dde1e8;border-radius:8px}
footer{font-size:13px;color:#4a5263;border-top:1px solid #dde1e8;margin-top:32px}
footer a{color:#1f5fa8}
"""


def _pagina_inicio(chuva: list[dict], calor: list[dict]) -> str:
    cidades = sorted({linha["cidade"] for linha in chuva})
    cartoes = []
    linhas = []
    for cidade in cidades:
        do_mes = [l for l in chuva if l["cidade"] == cidade]
        total = sum(l["precipitacao_total_mm"] for l in do_mes)
        pico = max(do_mes, key=lambda l: l["precipitacao_total_mm"])
        dias_calor = sum(l["dias_acima_35c"] for l in calor if l["cidade"] == cidade)
        linhas.append(
            "<tr>"
            f"<td>{html.escape(nome_cidade(cidade))}</td>"
            f"<td>{formatar(total)}</td>"
            f"<td>{html.escape(MESES[pico['mes'] - 1])}/{pico['ano']}</td>"
            f"<td>{formatar(pico['precipitacao_total_mm'])}</td>"
            f"<td>{dias_calor}</td>"
            "</tr>"
        )
    total_geral = sum(l["precipitacao_total_mm"] for l in chuva)
    dias_geral = sum(l["dias_acima_35c"] for l in calor)
    cartoes.append(f'<div class="cartao">Cidades<b>{len(cidades)}</b></div>')
    cartoes.append(f'<div class="cartao">Chuva somada em 2025<b>{formatar(total_geral, 0)} mm</b></div>')
    cartoes.append(f'<div class="cartao">Dias acima de 35 °C em 2025<b>{dias_geral}</b></div>')

    corpo = f"""
<p>Pergunta de negócio: <strong>em quais meses chove mais em cada cidade, e quantos dias por ano passam de 35 °C?</strong>
Os dados são diários, de 1º de janeiro a 31 de dezembro de 2025, em fuso America/Sao_Paulo.</p>
<div class="cartoes">{''.join(cartoes)}</div>
<h2>Resumo por cidade</h2>
<table>
<thead><tr><th>Cidade</th><th>Chuva total (mm)</th><th>Mês mais chuvoso</th><th>Chuva no mês (mm)</th><th>Dias acima de 35 °C</th></tr></thead>
<tbody>{''.join(linhas)}</tbody>
</table>
<p><a href="chuva.html">Ver chuva mês a mês</a> · <a href="calor.html">Ver dias acima de 35 °C</a></p>
"""
    return _pagina("Clima em 7 cidades brasileiras, 2025", corpo)


SCRIPT_CHUVA = """
<script>
const dados = JSON.parse(document.getElementById('dados').textContent);
const NOMES = __NOMES__;
const MESES = ['jan','fev','mar','abr','mai','jun','jul','ago','set','out','nov','dez'];
const sel = document.getElementById('cidade');
const cidades = [...new Set(dados.map(d => d.cidade))];
cidades.forEach(c => {
  const o = document.createElement('option');
  o.value = c; o.textContent = NOMES[c] || c; sel.appendChild(o);
});
function fmt(v, casas) {
  return v.toLocaleString('pt-BR', {minimumFractionDigits: casas, maximumFractionDigits: casas});
}
function desenhar() {
  const c = sel.value;
  const linhas = dados.filter(d => d.cidade === c).sort((a, b) => a.mes - b.mes);
  const max = Math.max(1, ...linhas.map(d => d.precipitacao_total_mm));
  const W = 900, H = 300, P = 40, barra = (W - 2 * P) / 12;
  const svg = document.getElementById('grafico');
  svg.innerHTML = '';
  const ns = 'http://www.w3.org/2000/svg';
  linhas.forEach((d, i) => {
    const h = (H - 2 * P) * d.precipitacao_total_mm / max;
    const r = document.createElementNS(ns, 'rect');
    r.setAttribute('x', P + i * barra + 6); r.setAttribute('width', barra - 12);
    r.setAttribute('y', H - P - h); r.setAttribute('height', h);
    r.setAttribute('fill', '#2f7ed8');
    const t = document.createElementNS(ns, 'title');
    t.textContent = MESES[d.mes - 1] + ': ' + fmt(d.precipitacao_total_mm, 1) + ' mm';
    r.appendChild(t); svg.appendChild(r);
    const lbl = document.createElementNS(ns, 'text');
    lbl.setAttribute('x', P + i * barra + barra / 2); lbl.setAttribute('y', H - P + 16);
    lbl.setAttribute('text-anchor', 'middle'); lbl.setAttribute('font-size', '12');
    lbl.textContent = MESES[d.mes - 1]; svg.appendChild(lbl);
  });
  const corpo = document.getElementById('linhas');
  corpo.innerHTML = '';
  linhas.forEach(d => {
    const tr = document.createElement('tr');
    [MESES[d.mes - 1] + '/' + d.ano, fmt(d.precipitacao_total_mm, 1), String(d.dias_com_chuva)]
      .forEach(t => { const td = document.createElement('td'); td.textContent = t; tr.appendChild(td); });
    corpo.appendChild(tr);
  });
  document.getElementById('titulo-cidade').textContent = NOMES[c] || c;
}
sel.addEventListener('change', desenhar);
desenhar();
</script>
"""


def _pagina_chuva(chuva: list[dict]) -> str:
    corpo = """
<p>Chuva acumulada por mês, a partir da soma diária de precipitação da Silver. Escolha uma cidade.</p>
<div class="controles"><label>Cidade: <select id="cidade"></select></label></div>
<h2 id="titulo-cidade"></h2>
<svg id="grafico" viewBox="0 0 900 300" role="img" aria-label="Chuva mensal em milímetros"></svg>
<h2>Valores mês a mês</h2>
<table>
<thead><tr><th>Mês</th><th>Chuva (mm)</th><th>Dias com chuva</th></tr></thead>
<tbody id="linhas"></tbody>
</table>
"""
    script = (
        f'<script type="application/json" id="dados">{_json_seguro(chuva)}</script>'
        + SCRIPT_CHUVA.replace("__NOMES__", _json_seguro(NOMES_CIDADES))
    )
    return _pagina("Chuva mensal por cidade, 2025", corpo, script)


SCRIPT_CALOR = """
<script>
const dados = JSON.parse(document.getElementById('dados').textContent);
const NOMES = __NOMES__;
const anos = [...new Set(dados.map(d => d.ano))].sort();
const cidades = [...new Set(dados.map(d => d.cidade))];
const tabela = document.getElementById('tabela');
const cab = '<tr><th>Cidade</th>' + anos.map(a => '<th>' + a + '</th>').join('') + '</tr>';
let corpo = '';
cidades.forEach(c => {
  const celulas = anos.map(a => {
    const d = dados.find(x => x.cidade === c && x.ano === a);
    return '<td>' + (d ? d.dias_acima_35c : '') + '</td>';
  }).join('');
  corpo += '<tr><td></td>' + celulas + '</tr>';
});
tabela.querySelector('thead').innerHTML = cab;
tabela.querySelector('tbody').innerHTML = corpo;
tabela.querySelectorAll('tbody tr').forEach((tr, i) => { tr.firstChild.textContent = NOMES[cidades[i]] || cidades[i]; });
</script>
"""


def _pagina_calor(calor: list[dict]) -> str:
    corpo = """
<p>Número de dias do ano em que a temperatura máxima ficou <strong>acima de 35 °C</strong>, por cidade.
Dias com exatamente 35 °C não entram na contagem.</p>
<h2>Dias por cidade e ano</h2>
<table id="tabela">
<thead></thead>
<tbody></tbody>
</table>
"""
    script = (
        f'<script type="application/json" id="dados">{_json_seguro(calor)}</script>'
        + SCRIPT_CALOR.replace("__NOMES__", _json_seguro(NOMES_CIDADES))
    )
    return _pagina("Dias acima de 35 °C por cidade", corpo, script)


def gerar_paginas(chuva: list[dict], calor: list[dict]) -> dict[str, str]:
    return {
        "index.html": _pagina_inicio(chuva, calor),
        "chuva.html": _pagina_chuva(chuva),
        "calor.html": _pagina_calor(calor),
    }


def escrever(paginas: dict[str, str], pasta: Path) -> list[Path]:
    pasta.mkdir(parents=True, exist_ok=True)
    caminhos = []
    for nome, conteudo in paginas.items():
        caminho = pasta / nome
        caminho.write_text(conteudo, encoding="utf-8")
        caminhos.append(caminho)
    return caminhos


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--saida", default=str(RAIZ / "_out"), help="pasta de saida do site")
    args = parser.parse_args()
    chuva, calor = carregar(
        PASTA_DADOS / "chuva_mensal_por_cidade.json",
        PASTA_DADOS / "dias_calor_extremo.json",
    )
    for caminho in escrever(gerar_paginas(chuva, calor), Path(args.saida)):
        print(f"gerado: {caminho}")


if __name__ == "__main__":
    main()
