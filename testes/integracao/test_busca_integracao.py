"""Integracao da busca com Neo4j, embedding e os dois rerankers reais.

Os chunks de teste sao curtos (uma frase) para o rerank 8B em CPU nao
levar minutos. A busca e feita com cascata reduzida (30 -> 6 -> 3); o
tamanho de producao (100 -> 20 -> 10) e coberto pelos testes unitarios.
"""
import uuid

import pytest

from backend.busca.config import ConfigBusca
from backend.busca.fabrica import criar_servico_busca
from backend.busca.rerank import ClienteRerank
from backend.ingestao.pipeline import PipelineIngestao
from dados.busca import BuscadorChunks
from dados.repositorio import RepositorioDocumentos

FATOS = {
    "neo4j": "O Neo4j é o banco de dados de grafos que armazena os chunks e os vetores do projeto.",
    "bm25": "O índice full-text do Lucene ordena os resultados de texto com o algoritmo BM25.",
    "porta": "O servidor de embedding do llama.cpp atende na porta 8084 da máquina local.",
    "cafe": "O café da manhã servido na cantina inclui pão de queijo e suco de laranja.",
    "futebol": "O campeonato de futebol do bairro acontece aos domingos no campo municipal.",
    "chuva": "A previsão do tempo indica chuva forte no litoral durante o fim de semana.",
}


@pytest.fixture(scope="module")
def config_busca():
    base = ConfigBusca.do_ambiente()
    return ConfigBusca(**{**base.__dict__, "candidatos": 30, "top_rapido": 6, "top_final": 3})


@pytest.fixture(scope="module")
def rerankers_online(config_busca):
    rapido = ClienteRerank(config_busca.rerank_rapido_url, "rapido-0.6B")
    denso = ClienteRerank(config_busca.rerank_denso_url, "denso-8B")
    fora = [r.nome for r in (rapido, denso) if not r.online()]
    if fora:
        pytest.skip(f"Rerankers fora do ar: {fora}")
    return rapido, denso


@pytest.fixture(scope="module")
def documentos_fatos(tmp_path_factory, tokenizador, cliente_embedding, driver, config_neo4j, llama_embedding):
    """Ingere um arquivo por fato e remove tudo ao final."""
    pasta = tmp_path_factory.mktemp(f"busca-{uuid.uuid4().hex[:8]}")
    repo = RepositorioDocumentos(driver, database=config_neo4j.database)
    pipeline = PipelineIngestao(tokenizador, cliente_embedding, repo, tokens_por_chunk=1024)
    ids = {}
    for nome, texto in FATOS.items():
        arquivo = pasta / f"{nome}.md"
        arquivo.write_text(texto, encoding="utf-8")
        ids[nome] = pipeline.ingerir_arquivo(arquivo, forcar=True).documento_id
    yield ids
    for arquivo in pasta.iterdir():
        repo.remover(caminho=arquivo.resolve().as_posix())


def test_search_vetorial_e_textual_no_neo4j(driver, config_neo4j, cliente_embedding, documentos_fatos):
    buscador = BuscadorChunks(driver, database=config_neo4j.database)
    vetor = cliente_embedding.gerar(["Qual banco de dados guarda os vetores?"])[0]

    vetoriais = buscador.buscar_vetorial(vetor, 50)
    textuais = buscador.buscar_textual('Qual "algoritmo" ordena: BM25?', 50)

    ids_teste = set(documentos_fatos.values())
    vet_teste = [c for c in vetoriais if c.documento_id in ids_teste]
    assert vet_teste[0].documento_id == documentos_fatos["neo4j"]
    assert all(0.0 <= c.score <= 1.0 for c in vetoriais)
    txt_teste = [c for c in textuais if c.documento_id in ids_teste]
    assert txt_teste[0].documento_id == documentos_fatos["bm25"]
    assert txt_teste[0].documento_nome == "bm25.md"


@pytest.mark.parametrize("pergunta, esperado", [
    ("Qual banco de dados guarda os vetores do projeto?", "neo4j"),
    ("Em que porta roda o servidor de embedding?", "porta"),
])
def test_busca_completa_com_os_dois_rerankers(driver, config_neo4j, config_busca, rerankers_online,
                                               documentos_fatos, pergunta, esperado):
    servico = criar_servico_busca(driver, config_busca, database=config_neo4j.database)

    r = servico.buscar(pergunta)

    assert r.completa, r.avisos
    assert r.etapas == ["vetorial", "bm25", "rrf", "rerank_rapido", "rerank_denso"]
    assert 1 <= len(r.chunks) <= config_busca.top_final
    assert r.chunks[0].documento_id == documentos_fatos[esperado]
    notas = [c.score_rerank_denso for c in r.chunks]
    assert notas == sorted(notas, reverse=True)
    assert all(c.score_rerank_rapido is not None for c in r.chunks)
    assert {"vetorial", "bm25", "rerank_rapido", "rerank_denso"} <= set(r.tempos_s)


def test_busca_degrada_quando_reranker_denso_esta_fora(driver, config_neo4j, config_busca,
                                                        rerankers_online, documentos_fatos):
    config = ConfigBusca(**{**config_busca.__dict__, "rerank_denso_url": "http://127.0.0.1:1"})
    servico = criar_servico_busca(driver, config, database=config_neo4j.database)

    r = servico.buscar("Qual banco de dados guarda os vetores do projeto?")

    assert not r.completa
    assert "rerank_denso" not in r.etapas and "rerank_rapido" in r.etapas
    assert any("denso-8B fora do ar" in a for a in r.avisos)
    assert r.chunks[0].documento_id == documentos_fatos["neo4j"]
