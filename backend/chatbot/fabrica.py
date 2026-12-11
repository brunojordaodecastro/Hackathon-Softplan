"""Montagem do :class:`AgenteChat` com os clientes reais."""

from __future__ import annotations

from neo4j import Driver

from backend.busca.config import ConfigBusca
from backend.busca.fabrica import criar_servico_busca
from backend.chatbot.agente import AgenteChat
from backend.chatbot.config import ConfigChat
from backend.chatbot.ollama import ClienteOllama


def criar_agente(
    driver: Driver,
    config_busca: ConfigBusca | None = None,
    config_chat: ConfigChat | None = None,
    database: str | None = None,
) -> tuple[AgenteChat, ClienteOllama]:
    """Cria o agente de chat ligado ao Neo4j, ao llama.cpp e ao Ollama.

    Parameters
    ----------
    driver : neo4j.Driver
        Driver conectado ao Neo4j. Quem chama continua responsavel por fecha-lo.
    config_busca : ConfigBusca or None, optional
        Configuracao da busca. ``None`` usa :meth:`ConfigBusca.do_ambiente`.
    config_chat : ConfigChat or None, optional
        Configuracao do chat. ``None`` usa :meth:`ConfigChat.do_ambiente`.
    database : str or None, optional
        Banco do Neo4j. ``None`` usa o banco padrao.

    Returns
    -------
    tuple (AgenteChat, ClienteOllama)
        O agente e o cliente do Ollama (a API usa o cliente para listar modelos).
    """
    config_chat = config_chat or ConfigChat.do_ambiente()
    ollama = ClienteOllama(
        config_chat.ollama_url, config_chat.modelo, timeout_s=config_chat.timeout_s
    )
    busca = criar_servico_busca(driver, config_busca, database=database)
    return AgenteChat(busca, ollama, config_chat), ollama
