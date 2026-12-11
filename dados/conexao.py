"""Configuracao e criacao da conexao com o Neo4j."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv
from neo4j import Driver, GraphDatabase

RAIZ_PROJETO = Path(__file__).resolve().parent.parent
"""Pasta raiz do projeto, onde fica o arquivo ``.env``."""


@dataclass(frozen=True)
class ConfigNeo4j:
    """Parametros de conexao com o Neo4j.

    Attributes
    ----------
    uri : str
        Endereco Bolt do servidor, por exemplo ``"bolt://localhost:7687"``.
    usuario : str
        Usuario do banco.
    senha : str
        Senha do usuario. Nao aparece no ``repr`` para nao vazar em logs.
    database : str or None, optional
        Nome do banco. ``None`` usa o banco padrao do servidor.
    """

    uri: str
    usuario: str
    senha: str = field(repr=False)
    database: str | None = None

    @classmethod
    def do_ambiente(cls, arquivo_env: str | Path | None = None) -> ConfigNeo4j:
        """Monta a configuracao a partir das variaveis de ambiente.

        Carrega o arquivo ``.env`` sem sobrescrever variaveis que ja
        existem no ambiente e le ``NEO4J_URI``, ``NEO4J_USER``,
        ``NEO4J_PASSWORD`` e, opcionalmente, ``NEO4J_DATABASE``.

        Parameters
        ----------
        arquivo_env : str or Path or None, optional
            Caminho do arquivo ``.env``. ``None`` usa o ``.env`` da raiz do
            projeto.

        Returns
        -------
        ConfigNeo4j
            Configuracao preenchida.

        Raises
        ------
        ValueError
            Se alguma variavel obrigatoria estiver ausente ou vazia.
        """
        load_dotenv(arquivo_env or RAIZ_PROJETO / ".env")
        obrigatorias = ("NEO4J_URI", "NEO4J_USER", "NEO4J_PASSWORD")
        faltando = [nome for nome in obrigatorias if not os.getenv(nome)]
        if faltando:
            raise ValueError(f"Variaveis de ambiente ausentes: {', '.join(faltando)}")
        return cls(
            uri=os.environ["NEO4J_URI"],
            usuario=os.environ["NEO4J_USER"],
            senha=os.environ["NEO4J_PASSWORD"],
            database=os.getenv("NEO4J_DATABASE") or None,
        )


def criar_driver(config: ConfigNeo4j | None = None) -> Driver:
    """Cria o driver do Neo4j.

    O driver mantem um pool de conexoes e deve ser criado uma vez por
    processo e fechado com ``driver.close()`` (ou usado em ``with``).

    Parameters
    ----------
    config : ConfigNeo4j or None, optional
        Configuracao de conexao. ``None`` usa :meth:`ConfigNeo4j.do_ambiente`.

    Returns
    -------
    neo4j.Driver
        Driver pronto para uso. A conexao so e aberta na primeira consulta;
        use :func:`verificar_conexao` para testar antes.
    """
    config = config or ConfigNeo4j.do_ambiente()
    return GraphDatabase.driver(config.uri, auth=(config.usuario, config.senha))


def verificar_conexao(driver: Driver) -> str:
    """Confirma que o servidor esta acessivel e que as credenciais funcionam.

    Parameters
    ----------
    driver : neo4j.Driver
        Driver criado por :func:`criar_driver`.

    Returns
    -------
    str
        Identificacao do servidor, por exemplo ``"Neo4j/2026.11.0"``.

    Raises
    ------
    neo4j.exceptions.ServiceUnavailable
        Se o servidor nao responder.
    neo4j.exceptions.AuthError
        Se usuario ou senha estiverem errados.
    """
    driver.verify_connectivity()
    return driver.get_server_info().agent
