"""Testes do portal HTML (commit 10). Sem Spark: usa os JSON exportados da Gold."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from clima import config
from reports import gerar_portal as gp

RAIZ = Path(__file__).resolve().parents[1]
CHUVA = RAIZ / "reports" / "dados" / "chuva_mensal_por_cidade.json"
CALOR = RAIZ / "reports" / "dados" / "dias_calor_extremo.json"


@pytest.fixture(scope="module")
def paginas():
    chuva, calor = gp.carregar(CHUVA, CALOR)
    return gp.gerar_paginas(chuva, calor), chuva, calor


def test_gera_as_tres_paginas(paginas):
    conteudo, _, _ = paginas
    assert set(conteudo) == {"index.html", "chuva.html", "calor.html"}


def test_cada_pagina_tem_atribuicao_open_meteo_cc_by(paginas):
    conteudo, _, _ = paginas
    for nome, html in conteudo.items():
        assert "Open-Meteo" in html, nome
        assert "CC BY 4.0" in html, nome


def test_paginas_em_portugues_brasileiro(paginas):
    conteudo, _, _ = paginas
    for html in conteudo.values():
        assert 'lang="pt-BR"' in html


def test_sem_recursos_externos_nem_anuncios(paginas):
    conteudo, _, _ = paginas
    for nome, html in conteudo.items():
        assert not re.search(r'<script[^>]+src=', html), nome
        assert not re.search(r'<link\b', html), nome
        assert not re.search(r'<img\b', html), nome
        assert "adsbygoogle" not in html and "googletag" not in html, nome


def test_total_de_chuva_na_inicio_bate_com_os_dados(paginas):
    conteudo, chuva, _ = paginas
    total = sum(l["precipitacao_total_mm"] for l in chuva)
    assert gp.formatar(total, 0) + " mm" in conteudo["index.html"]


def test_dias_de_calor_na_inicio_batem_com_os_dados(paginas):
    conteudo, _, calor = paginas
    dias = sum(l["dias_acima_35c"] for l in calor)
    assert f"<b>{dias}</b>" in conteudo["index.html"]


def test_nomes_de_cidades_iguais_ao_config():
    assert set(gp.NOMES_CIDADES) == set(config.CIDADES)


def test_formatar_numero_pt_br():
    assert gp.formatar(1234.5) == "1.234,5"
    assert gp.formatar(0.25, 2) == "0,25"


def test_json_seguro_nao_fecha_a_tag_script():
    saida = gp._json_seguro({"x": "</script><script>alert(1)</script>"})
    assert "</" not in saida
    assert json.loads(saida.replace("<\\/", "</")) == {"x": "</script><script>alert(1)</script>"}


def test_texto_do_usuario_e_escapado_no_titulo():
    html = gp._pagina("<b>oi</b>", "<p>corpo</p>")
    assert "<title>&lt;b&gt;oi&lt;/b&gt;</title>" in html


def test_escrever_cria_arquivos(tmp_path, paginas):
    conteudo, _, _ = paginas
    caminhos = gp.escrever(conteudo, tmp_path / "site")
    assert sorted(p.name for p in caminhos) == ["calor.html", "chuva.html", "index.html"]
    assert (tmp_path / "site" / "index.html").read_text(encoding="utf-8") == conteudo["index.html"]


@pytest.mark.skipif(shutil.which("node") is None, reason="node nao instalado")
@pytest.mark.parametrize("pagina", ["chuva.html", "calor.html"])
def test_javascript_das_paginas_tem_sintaxe_valida(tmp_path, paginas, pagina):
    conteudo, _, _ = paginas
    trecho = re.search(r"<script>(.*?)</script>", conteudo[pagina], re.S).group(1)
    arquivo = tmp_path / "trecho.js"
    arquivo.write_text(trecho, encoding="utf-8")
    resultado = subprocess.run(["node", "--check", str(arquivo)], capture_output=True, text=True)
    assert resultado.returncode == 0, resultado.stderr
