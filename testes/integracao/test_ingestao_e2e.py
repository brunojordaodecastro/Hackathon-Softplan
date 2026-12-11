"""Integracao ponta a ponta: arquivo -> llama-server (tokens e vetores) -> Neo4j."""

import pytest

from backend.ingestao.pipeline import PipelineIngestao
from dados.esquema import INDICE_VETORIAL
from dados.repositorio import RepositorioDocumentos

PARAGRAFOS = [
    "O Neo4j é um banco de dados de grafos que guarda nós e relacionamentos.",
    "A ingestão divide cada documento em chunks de tamanho fixo medido em tokens.",
    "Cada chunk recebe um vetor gerado pelo modelo Qwen3-Embedding-8B via llama.cpp.",
    "O índice vetorial HNSW permite encontrar chunks semanticamente parecidos com a pergunta.",
    "O índice full-text usa o Lucene, que ordena os resultados pelo algoritmo BM25.",
]


def test_tokenizador_bate_com_o_servidor(tokenizador):
    texto = "Ingestão de ações: coração, pão e 😀 emoji."
    comprimentos = tokenizador.comprimentos_em_bytes(texto)
    assert sum(comprimentos) == len(texto.encode("utf-8"))
    assert 5 < len(comprimentos) < len(texto)


def test_embedding_tem_a_dimensao_configurada(cliente_embedding, config_ingestao):
    vetores = cliente_embedding.gerar(["primeiro texto", "segundo texto"])
    assert len(vetores) == 2
    assert all(len(v) == config_ingestao.embedding_dim for v in vetores)


@pytest.fixture
def pipeline_real(tokenizador, cliente_embedding, driver, config_neo4j, config_ingestao):
    repo = RepositorioDocumentos(driver, database=config_neo4j.database)
    return PipelineIngestao(
        tokenizador, cliente_embedding, repo, config_ingestao.tokens_por_chunk
    ), repo


@pytest.fixture
def documento_longo(tmp_path, tokenizador, config_ingestao):
    """Arquivo com pouco mais de 2 chunks de texto; o teste remove o que gravar no banco."""
    texto, i = "", 0
    alvo = 2 * config_ingestao.tokens_por_chunk + 200
    while tokenizador.contar(texto) < alvo:
        texto += f"Seção {i}. " + " ".join(PARAGRAFOS) + "\n\n"
        i += 1
    arquivo = tmp_path / "manual_neo4j.md"
    arquivo.write_text(texto, encoding="utf-8")
    return arquivo


def test_ingestao_ponta_a_ponta(
    pipeline_real, documento_longo, driver, cliente_embedding, config_ingestao
):
    pipeline, repo = pipeline_real
    caminho = documento_longo.resolve().as_posix()
    tamanho = config_ingestao.tokens_por_chunk
    try:
        r = pipeline.ingerir_arquivo(documento_longo)

        # 1. chunks estaticos: todos com `tamanho` tokens, exceto o ultimo
        assert r.status == "ingerido"
        assert r.n_chunks == 3
        chunks = driver.execute_query(
            "MATCH (:Documento {id: $id})-[:TEM_CHUNK]->(c:Chunk) "
            "RETURN c.indice AS indice, c.n_tokens AS n_tokens, c.texto AS texto, "
            "size(c.embedding) AS dim ORDER BY c.indice",
            parameters_={"id": r.documento_id},
        ).records
        n_tokens = [c["n_tokens"] for c in chunks]
        assert all(abs(n - tamanho) <= 3 for n in n_tokens[:-1]), n_tokens
        assert sum(n_tokens) == r.n_tokens
        assert all(c["dim"] == config_ingestao.embedding_dim for c in chunks)
        assert "".join(c["texto"] for c in chunks) == documento_longo.read_text(encoding="utf-8")

        # 2. o vetor de uma pergunta encontra chunks deste documento
        pergunta = cliente_embedding.gerar(["Qual algoritmo o índice full-text usa para ordenar?"])[
            0
        ]
        achados = driver.execute_query(
            "CALL db.index.vector.queryNodes($indice, 10, $v) YIELD node, score "
            "RETURN node.documento_id AS doc, score",
            parameters_={"indice": INDICE_VETORIAL, "v": pergunta},
        ).records
        assert any(a["doc"] == r.documento_id for a in achados)

        # 3. reingerir o mesmo conteudo nao duplica
        assert pipeline.ingerir_arquivo(documento_longo).status == "ignorado"
        assert repo.contar_chunks(r.documento_id) == 3

        # 4. alterar o arquivo substitui a versao antiga
        documento_longo.write_text("Versão curta do manual.", encoding="utf-8")
        r2 = pipeline.ingerir_arquivo(documento_longo)
        assert (r2.status, r2.n_chunks) == ("ingerido", 1)
        assert not repo.documento_existe(r.documento_id)
        docs = driver.execute_query(
            "MATCH (d:Documento {caminho: $c}) RETURN count(d) AS n", parameters_={"c": caminho}
        ).records[0]["n"]
        assert docs == 1
    finally:
        repo.remover(caminho=caminho)
