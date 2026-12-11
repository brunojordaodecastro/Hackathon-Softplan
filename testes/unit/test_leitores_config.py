"""Testes unitarios dos leitores de arquivo, da configuracao e das validacoes da camada de dados."""

import hashlib

import pytest

from backend.ingestao.config import ConfigIngestao
from backend.ingestao.leitores import ler_documento, listar_arquivos
from dados.conexao import ConfigNeo4j
from dados.esquema import criar_esquema
from dados.modelos import Chunk, Documento
from dados.repositorio import RepositorioDocumentos, _em_lotes

# ------------------------------------------------------------------- leitores


def test_ler_documento_normaliza_quebras_e_bom(tmp_path):
    arquivo = tmp_path / "doc.md"
    arquivo.write_bytes("\ufeffLinha 1\r\nLinha 2\rLinha 3".encode("utf-8"))
    doc = ler_documento(arquivo)
    assert doc.texto == "Linha 1\nLinha 2\nLinha 3"
    assert doc.id == hashlib.sha256(doc.texto.encode("utf-8")).hexdigest()
    assert doc.nome == "doc.md"
    assert doc.caminho == arquivo.resolve().as_posix()


def test_mesmo_conteudo_gera_mesmo_id_em_arquivos_diferentes(tmp_path):
    (tmp_path / "a.txt").write_text("conteudo", encoding="utf-8")
    (tmp_path / "b.txt").write_bytes(b"conteudo")
    assert ler_documento(tmp_path / "a.txt").id == ler_documento(tmp_path / "b.txt").id


def test_ler_documento_rejeita_extensao(tmp_path):
    arquivo = tmp_path / "planilha.xlsx"
    arquivo.write_text("a,b", encoding="utf-8")
    with pytest.raises(ValueError, match="nao suportada"):
        ler_documento(arquivo)


def test_ler_documento_inexistente(tmp_path):
    with pytest.raises(FileNotFoundError):
        ler_documento(tmp_path / "nao_existe.txt")


def test_listar_arquivos_filtra_extensoes_e_respeita_recursao(tmp_path):
    (tmp_path / "sub").mkdir()
    for nome in ("b.md", "a.txt", "c.xlsx", "sub/d.TXT"):
        (tmp_path / nome).write_text("x", encoding="utf-8")
    assert [p.name for p in listar_arquivos(tmp_path)] == ["a.txt", "b.md", "d.TXT"]
    assert [p.name for p in listar_arquivos(tmp_path, recursivo=False)] == ["a.txt", "b.md"]


def test_listar_arquivos_pasta_inexistente(tmp_path):
    with pytest.raises(NotADirectoryError):
        listar_arquivos(tmp_path / "nada")


# ---------------------------------------------------------------- configuracao


def test_config_ingestao_le_ambiente(monkeypatch, tmp_path):
    monkeypatch.setenv("EMBEDDING_URL", "http://x:1/")
    monkeypatch.setenv("EMBEDDING_DIM", "1024")
    monkeypatch.setenv("CHUNK_TOKENS", "512")
    monkeypatch.delenv("EMBEDDING_LOTE", raising=False)
    cfg = ConfigIngestao.do_ambiente(tmp_path / "inexistente.env")
    assert (cfg.embedding_url, cfg.embedding_dim, cfg.tokens_por_chunk, cfg.lote_embedding) == (
        "http://x:1",
        1024,
        512,
        4,
    )


def test_config_ingestao_rejeita_valor_invalido(monkeypatch, tmp_path):
    monkeypatch.setenv("CHUNK_TOKENS", "0")
    with pytest.raises(ValueError, match="tokens_por_chunk"):
        ConfigIngestao.do_ambiente(tmp_path / "inexistente.env")


def test_config_neo4j_exige_variaveis(monkeypatch, tmp_path):
    for nome in ("NEO4J_URI", "NEO4J_USER", "NEO4J_PASSWORD"):
        monkeypatch.delenv(nome, raising=False)
    with pytest.raises(ValueError, match="NEO4J_URI"):
        ConfigNeo4j.do_ambiente(tmp_path / "inexistente.env")


def test_config_neo4j_nao_mostra_senha(monkeypatch, tmp_path):
    monkeypatch.setenv("NEO4J_URI", "bolt://h:7687")
    monkeypatch.setenv("NEO4J_USER", "u")
    monkeypatch.setenv("NEO4J_PASSWORD", "segredo")
    assert "segredo" not in repr(ConfigNeo4j.do_ambiente(tmp_path / "inexistente.env"))


# ------------------------------------------------------- validacoes de dados


@pytest.mark.parametrize("dimensao", [0, 4097])
def test_criar_esquema_rejeita_dimensao_antes_de_tocar_no_banco(dimensao):
    with pytest.raises(ValueError, match="dimensao"):
        criar_esquema(driver=None, dimensao=dimensao)


def test_repositorio_rejeita_chunk_de_outro_documento():
    doc = Documento("doc1", "/x.txt", "x.txt", "texto")
    intruso = Chunk("doc2:0", "doc2", 0, "texto", 1, [0.0])
    with pytest.raises(ValueError, match="outro documento"):
        RepositorioDocumentos(driver=None).salvar(doc, [intruso])


def test_em_lotes():
    assert [list(lote) for lote in _em_lotes(list(range(5)), 2)] == [[0, 1], [2, 3], [4]]
