"""Testes dos hashes SHA-256 usados nos snapshots."""

import hashlib

from clima.hashing import hash_arquivo, hash_canonico


def test_hash_canonico_ignora_ordem_das_chaves():
    a = {"latitude": -23.5, "daily": {"time": ["2025-01-01"], "precipitation_sum": [0.0]}}
    b = {"daily": {"precipitation_sum": [0.0], "time": ["2025-01-01"]}, "latitude": -23.5}
    assert hash_canonico(a) == hash_canonico(b)


def test_hash_canonico_e_deterministico():
    obj = {"x": [1, 2, 3], "y": "valor"}
    assert hash_canonico(obj) == hash_canonico(obj)


def test_hash_canonico_muda_quando_um_valor_muda():
    antes = {"daily": {"precipitation_sum": [0.0, 1.2]}}
    depois = {"daily": {"precipitation_sum": [0.0, 1.3]}}
    assert hash_canonico(antes) != hash_canonico(depois)


def test_hash_canonico_muda_quando_uma_lista_muda_de_ordem():
    assert hash_canonico([1, 2]) != hash_canonico([2, 1])


def test_hash_canonico_aceita_acentos_de_forma_estavel():
    obj = {"cidade": "São Paulo"}
    esperado = hashlib.sha256('{"cidade":"São Paulo"}'.encode("utf-8")).hexdigest()
    assert hash_canonico(obj) == esperado


def test_hash_canonico_e_sha256_de_hex_com_64_caracteres():
    valor = hash_canonico({"a": 1})
    assert len(valor) == 64
    int(valor, 16)  # so hexadecimal


def test_hash_arquivo_bate_com_hashlib(tmp_path):
    caminho = tmp_path / "snapshot.json"
    conteudo = b'{"resposta": {"daily": {"time": []}}}'
    caminho.write_bytes(conteudo)
    assert hash_arquivo(str(caminho)) == hashlib.sha256(conteudo).hexdigest()


def test_hash_arquivo_muda_quando_um_byte_muda(tmp_path):
    caminho = tmp_path / "snapshot.json"
    caminho.write_bytes(b"abc")
    antes = hash_arquivo(str(caminho))
    caminho.write_bytes(b"abd")
    assert hash_arquivo(str(caminho)) != antes


def test_hash_arquivo_le_arquivos_maiores_que_um_bloco(tmp_path):
    caminho = tmp_path / "grande.json"
    conteudo = b"x" * (3 * (1 << 20) + 17)
    caminho.write_bytes(conteudo)
    assert hash_arquivo(str(caminho)) == hashlib.sha256(conteudo).hexdigest()
