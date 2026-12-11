"""Fixtures dos testes de integracao.

Os testes usam o Neo4j e o llama-server reais configurados no ``.env``.
Se algum servico estiver fora do ar, os testes que dependem dele sao
pulados (``skip``) em vez de falhar.

Os dados de teste ficam isolados: cada teste grava documentos com
caminhos dentro de ``tmp_path`` (ou ids com prefixo ``teste-``) e os
remove ao final. Documentos reais do banco nao sao tocados.
"""

import logging

import httpx
import pytest

from backend.ingestao.config import ConfigIngestao
from backend.ingestao.embeddings import ClienteEmbedding
from backend.ingestao.tokenizador import TokenizadorLlama
from dados.conexao import ConfigNeo4j, criar_driver, verificar_conexao
from dados.esquema import criar_esquema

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
