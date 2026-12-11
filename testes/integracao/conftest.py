"""Fixtures dos testes de integracao.

Os testes usam o Neo4j e o llama-server reais configurados no ``.env``.
Se algum servico estiver fora do ar, os testes que dependem dele sao
pulados (``skip``) em vez de falhar.

Os dados de teste ficam isolados: cada teste grava documentos com
caminhos dentro de ``tmp_path`` (ou ids com prefixo ``teste-``) e os
remove ao final. Documentos reais do banco nao sao tocados.
"""

import logging
import uuid

import httpx
import pytest

from backend.busca.config import ConfigBusca
from backend.busca.rerank import ClienteRerank
from backend.chatbot.config import ConfigChat
from backend.chatbot.ollama import ClienteOllama
from backend.ingestao.config import ConfigIngestao
from backend.ingestao.embeddings import ClienteEmbedding
from backend.ingestao.pipeline import PipelineIngestao
from backend.ingestao.tokenizador import TokenizadorLlama
from dados.conexao import ConfigNeo4j, criar_driver, verificar_conexao
from dados.esquema import criar_esquema
from dados.repositorio import RepositorioDocumentos

logging.getLogger("neo4j.notifications").setLevel(logging.ERROR)


def pytest_collection_modifyitems(items):
    """Marca como ``integracao`` todos os testes desta pasta."""
    for item in items:
        if "integracao" in item.nodeid.replace("\\", "/").split("/"):
            item.add_marker(pytest.mark.integracao)


@pytest.fixture(scope="session")
def config_ingestao():
    return ConfigIngestao.do_ambiente()


@pytest.fixture(scope="session")
def config_neo4j():
    return ConfigNeo4j.do_ambiente()


@pytest.fixture(scope="session")
def driver(config_neo4j, config_ingestao):
    """Driver do Neo4j com o esquema criado; pula se o banco estiver fora do ar."""
    drv = criar_driver(config_neo4j)
    try:
        verificar_conexao(drv)
    except Exception as erro:  # noqa: BLE001
        drv.close()
        pytest.skip(f"Neo4j indisponivel: {erro}")
    criar_esquema(drv, config_ingestao.embedding_dim, database=config_neo4j.database)
    yield drv
    drv.close()


@pytest.fixture(scope="session")
def llama_embedding(config_ingestao):
    """URL do llama-server de embedding; pula se ele estiver fora do ar."""
    try:
        httpx.get(f"{config_ingestao.embedding_url}/health", timeout=5).raise_for_status()
    except httpx.HTTPError as erro:
        pytest.skip(
            f"llama-server de embedding indisponivel em {config_ingestao.embedding_url}: {erro}"
        )
    return config_ingestao.embedding_url


FATOS = {
    "neo4j": "O Neo4j é o banco de dados de grafos que armazena os chunks e os vetores do projeto.",
    "bm25": "O índice full-text do Lucene ordena os resultados de texto com o algoritmo BM25.",
    "porta": "O servidor de embedding do llama.cpp atende na porta 8084 da máquina local.",
    "cafe": "O café da manhã servido na cantina inclui pão de queijo e suco de laranja.",
    "futebol": "O campeonato de futebol do bairro acontece aos domingos no campo municipal.",
    "chuva": "A previsão do tempo indica chuva forte no litoral durante o fim de semana.",
}
"""Documentos curtos de teste: um assunto por arquivo, para saber qual deve vencer a busca."""


@pytest.fixture(scope="session")
def fatos():
    """Textos dos documentos de teste, ``{nome: texto}``."""
    return dict(FATOS)


@pytest.fixture(scope="session")
def documentos_fatos(
    tmp_path_factory, tokenizador, cliente_embedding, driver, config_neo4j, config_ingestao
):
    """Ingere um arquivo por fato (``<nome>.md``) e remove tudo ao final da sessao.

    Devolve ``{nome: documento_id}``.
    """
    pasta = tmp_path_factory.mktemp(f"fatos-{uuid.uuid4().hex[:8]}")
    repo = RepositorioDocumentos(driver, database=config_neo4j.database)
    pipeline = PipelineIngestao(
        tokenizador, cliente_embedding, repo, config_ingestao.tokens_por_chunk
    )
    ids = {}
    for nome, texto in FATOS.items():
        arquivo = pasta / f"{nome}.md"
        arquivo.write_text(texto, encoding="utf-8")
        ids[nome] = pipeline.ingerir_arquivo(arquivo, forcar=True).documento_id
    yield ids
    for arquivo in pasta.iterdir():
        repo.remover(caminho=arquivo.resolve().as_posix())


@pytest.fixture(scope="session")
def config_busca():
    """Configuracao de busca do ``.env``."""
    return ConfigBusca.do_ambiente()


@pytest.fixture(scope="session")
def reranker_rapido(config_busca):
    """Cliente do reranker 0.6B; pula se ele estiver fora do ar."""
    cliente = ClienteRerank(config_busca.rerank_rapido_url, "rapido-0.6B")
    if not cliente.online():
        pytest.skip(f"Reranker 0.6B fora do ar em {config_busca.rerank_rapido_url}")
    return cliente


@pytest.fixture(scope="session")
def config_chat():
    """Configuracao do chat do ``.env``."""
    return ConfigChat.do_ambiente()


@pytest.fixture(scope="session")
def ollama(config_chat):
    """Cliente do Ollama; pula se ele estiver fora do ar ou sem o modelo de chat."""
    cliente = ClienteOllama(
        config_chat.ollama_url, config_chat.modelo, timeout_s=config_chat.timeout_s
    )
    if not cliente.online():
        pytest.skip(f"Ollama fora do ar em {config_chat.ollama_url}")
    if config_chat.modelo not in cliente.modelos():
        pytest.skip(f"Modelo {config_chat.modelo} nao instalado no Ollama")
    return cliente


@pytest.fixture(scope="session")
def tokenizador(llama_embedding, config_ingestao):
    return TokenizadorLlama(llama_embedding, timeout_s=config_ingestao.timeout_s)


@pytest.fixture(scope="session")
def cliente_embedding(llama_embedding, config_ingestao):
    return ClienteEmbedding(
        llama_embedding,
        config_ingestao.embedding_dim,
        config_ingestao.lote_embedding,
        timeout_s=config_ingestao.timeout_s,
    )
