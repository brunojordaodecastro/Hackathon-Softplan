"""Testes unitarios do pipeline de ingestao com dependencias falsas."""

import pytest

from backend.ingestao.pipeline import PipelineIngestao


class TokenizadorFalso:
    """Um token por caractere."""

    def __init__(self):
        self.chamadas = 0

    def comprimentos_em_bytes(self, texto):
        self.chamadas += 1
        return [len(c.encode("utf-8")) for c in texto]


class EmbeddingFalso:
    """Vetor ``[len(texto), indice_da_chamada]`` por texto."""

    def __init__(self, falhar=False):
        self.textos = []
        self.falhar = falhar

    def gerar(self, textos):
        if self.falhar:
            raise RuntimeError("servidor fora do ar")
        self.textos.extend(textos)
        return [[float(len(t)), float(i)] for i, t in enumerate(textos)]


class RepositorioFalso:
    """Guarda em memoria o que seria gravado no Neo4j."""

    def __init__(self, existentes=()):
        self.existentes = set(existentes)
        self.salvos = {}

    def documento_existe(self, documento_id):
        return documento_id in self.existentes

    def salvar(self, documento, chunks):
        self.salvos[documento.id] = (documento, list(chunks))
        self.existentes.add(documento.id)
        return len(chunks)


@pytest.fixture
def pipeline_falso():
    tok, emb, repo = TokenizadorFalso(), EmbeddingFalso(), RepositorioFalso()
    return PipelineIngestao(tok, emb, repo, tokens_por_chunk=10), tok, emb, repo


def test_ingere_arquivo_em_chunks_de_tamanho_fixo(tmp_path, pipeline_falso):
    pipeline, _, emb, repo = pipeline_falso
    arquivo = tmp_path / "doc.txt"
    arquivo.write_text("x" * 25, encoding="utf-8")

    r = pipeline.ingerir_arquivo(arquivo)

    assert (r.status, r.n_chunks, r.n_tokens) == ("ingerido", 3, 25)
    doc, chunks = repo.salvos[r.documento_id]
    assert [c.n_tokens for c in chunks] == [10, 10, 5]
    assert [c.id for c in chunks] == [f"{doc.id}:{i}" for i in range(3)]
    assert all(c.documento_id == doc.id for c in chunks)
    assert [c.embedding[0] for c in chunks] == [10.0, 10.0, 5.0]
    assert emb.textos == [c.texto for c in chunks]


def test_conteudo_ja_ingerido_e_ignorado_sem_tokenizar(tmp_path, pipeline_falso):
    pipeline, tok, _, repo = pipeline_falso
    arquivo = tmp_path / "doc.txt"
    arquivo.write_text("abc", encoding="utf-8")
    pipeline.ingerir_arquivo(arquivo)

    r = pipeline.ingerir_arquivo(arquivo)

    assert r.status == "ignorado"
    assert tok.chamadas == 1
    assert len(repo.salvos) == 1


def test_forcar_reprocessa_conteudo_ja_ingerido(tmp_path, pipeline_falso):
    pipeline, tok, _, _ = pipeline_falso
    arquivo = tmp_path / "doc.txt"
    arquivo.write_text("abc", encoding="utf-8")
    pipeline.ingerir_arquivo(arquivo)

    assert pipeline.ingerir_arquivo(arquivo, forcar=True).status == "ingerido"
    assert tok.chamadas == 2


def test_arquivo_vazio_nao_e_gravado(tmp_path, pipeline_falso):
    pipeline, _, _, repo = pipeline_falso
    arquivo = tmp_path / "vazio.md"
    arquivo.write_text("  \n\n ", encoding="utf-8")

    assert pipeline.ingerir_arquivo(arquivo).status == "vazio"
    assert repo.salvos == {}


def test_ingerir_pasta_continua_apos_erro(tmp_path):
    (tmp_path / "a.txt").write_text("bom", encoding="utf-8")
    (tmp_path / "b.txt").write_bytes(b"\xff\xfe invalido")  # nao e UTF-8
    (tmp_path / "c.md").write_text("tambem bom", encoding="utf-8")
    repo = RepositorioFalso()
    pipeline = PipelineIngestao(TokenizadorFalso(), EmbeddingFalso(), repo, tokens_por_chunk=10)

    resultados = pipeline.ingerir_pasta(tmp_path)

    assert [r.status for r in resultados] == ["ingerido", "erro", "ingerido"]
    assert "UnicodeDecodeError" in resultados[1].erro
    assert len(repo.salvos) == 2


def test_falha_no_embedding_nao_grava_nada(tmp_path):
    arquivo = tmp_path / "doc.txt"
    arquivo.write_text("abc", encoding="utf-8")
    repo = RepositorioFalso()
    pipeline = PipelineIngestao(TokenizadorFalso(), EmbeddingFalso(falhar=True), repo)

    with pytest.raises(RuntimeError, match="fora do ar"):
        pipeline.ingerir_arquivo(arquivo)
    assert repo.salvos == {}


def test_tamanho_de_chunk_invalido():
    with pytest.raises(ValueError):
        PipelineIngestao(
            TokenizadorFalso(), EmbeddingFalso(), RepositorioFalso(), tokens_por_chunk=0
        )
