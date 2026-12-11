"""Montagem do :class:`ServicoBusca` com os clientes reais."""
from __future__ import annotations

from neo4j import Driver

from backend.busca.config import ConfigBusca
from backend.busca.rerank import ClienteRerank
from backend.busca.servico import ServicoBusca
from backend.ingestao.embeddings import ClienteEmbedding
from dados.busca import BuscadorChunks


def criar_servico_busca(driver: Driver, config: ConfigBusca | None = None,
                        database: str | None = None) -> ServicoBusca:
    """Cria o servico de busca ligado ao Neo4j e aos servidores llama.cpp.

    Parameters
    ----------
    driver : neo4j.Driver
        Driver conectado ao Neo4j. Quem chama continua responsavel por
        fecha-lo.
    config : ConfigBusca or None, optional
        Configuracao. ``None`` usa :meth:`ConfigBusca.do_ambiente`.
    database : str or None, optional
        Banco do Neo4j. ``None`` usa o banco padrao.

    Returns
    -------
    ServicoBusca
        Servico pronto para :meth:`ServicoBusca.buscar`.
    """
    config = config or ConfigBusca.do_ambiente()
    return ServicoBusca(
        buscador=BuscadorChunks(driver, database=database),
        embedding=ClienteEmbedding(config.embedding_url, config.embedding_dim,
                                   timeout_s=config.timeout_embedding_s),
        rerank_rapido=ClienteRerank(config.rerank_rapido_url, "rapido-0.6B",
                                    timeout_s=config.timeout_rerank_s),
        rerank_denso=ClienteRerank(config.rerank_denso_url, "denso-8B",
                                   timeout_s=config.timeout_rerank_s),
        config=config,
    )
