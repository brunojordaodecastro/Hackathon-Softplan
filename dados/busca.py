"""Consultas de busca nos indices vetorial e full-text (BM25) dos chunks.

As consultas usam a clausula ``SEARCH`` do Cypher 25 (Neo4j 2026.01+), que
substitui os procedimentos obsoletos ``db.index.vector.queryNodes`` e
``db.index.fulltext.queryNodes``.
"""

from __future__ import annotations

import re

from neo4j import Driver

from dados.esquema import INDICE_TEXTUAL, INDICE_VETORIAL
from dados.modelos import ChunkEncontrado

_RETORNO = (
    "OPTIONAL MATCH (d:Documento)-[:TEM_CHUNK]->(c) "
    "RETURN c.id AS id, c.documento_id AS documento_id, d.nome AS documento_nome, "
    "c.indice AS indice, c.texto AS texto, c.n_tokens AS n_tokens, score "
    "ORDER BY score DESC, id"
)
_CYPHER_VETORIAL = (
    f"CYPHER 25 MATCH (c:Chunk) "
    f"SEARCH c IN (VECTOR INDEX {INDICE_VETORIAL} FOR $vetor LIMIT $k) SCORE AS score " + _RETORNO
)
_CYPHER_TEXTUAL = (
    f"CYPHER 25 MATCH (c:Chunk) "
    f"SEARCH c IN (FULLTEXT INDEX {INDICE_TEXTUAL} FOR $consulta LIMIT $k) SCORE AS score "
    + _RETORNO
)
_ESPECIAIS_LUCENE = re.compile(r'([+\-&|!(){}\[\]^"~*?:\\/])')


def escapar_lucene(texto: str) -> str:
    """Prepara um texto livre para ser usado como consulta Lucene.

    O indice full-text interpreta a consulta com a sintaxe do Lucene, onde
    caracteres como ``?``, ``:`` e ``"`` e as palavras ``AND``/``OR``/``NOT``
    sao operadores. Esta funcao escapa os caracteres especiais e passa tudo
    para minusculas, entao a pergunta do usuario e tratada como uma lista de
    termos ligados por OR (o padrao do Lucene, ranqueado por BM25).

    Parameters
    ----------
    texto : str
        Pergunta ou termos digitados pelo usuario.

    Returns
    -------
    str
        Consulta segura, sem operadores. Pode ser vazia se o texto so tiver
        espacos.
    """
    return _ESPECIAIS_LUCENE.sub(r"\\\1", " ".join(texto.lower().split()))


class BuscadorChunks:
    """Executa buscas vetoriais e textuais sobre os chunks no Neo4j.

    Parameters
    ----------
    driver : neo4j.Driver
        Driver conectado ao Neo4j. O buscador nao fecha o driver.
    database : str or None, optional
        Banco de destino. ``None`` usa o banco padrao.
    """

    def __init__(self, driver: Driver, database: str | None = None) -> None:
        self._driver = driver
        self._database = database

    def total_chunks(self) -> int:
        """Conta quantos chunks existem no banco.

        Returns
        -------
        int
            Quantidade de nos ``:Chunk``.
        """
        registros = self._driver.execute_query(
            "MATCH (c:Chunk) RETURN count(c) AS n", database_=self._database
        ).records
        return int(registros[0]["n"])

    def buscar_vetorial(self, vetor: list[float], k: int) -> list[ChunkEncontrado]:
        """Busca os ``k`` chunks mais proximos de um vetor (HNSW, cosseno).

        Parameters
        ----------
        vetor : list of float
            Embedding da consulta, com a mesma dimensao do indice.
        k : int
            Quantidade maxima de chunks a devolver. Deve ser >= 1.

        Returns
        -------
        list of ChunkEncontrado
            Chunks em ordem decrescente de similaridade. ``score`` esta em
            [0, 1], onde 1 e identico.

        Raises
        ------
        ValueError
            Se ``k`` for menor que 1 ou ``vetor`` estiver vazio.
        neo4j.exceptions.Neo4jError
            Se a dimensao do vetor nao for a do indice.
        """
        if k < 1:
            raise ValueError("k deve ser >= 1")
        if not vetor:
            raise ValueError("vetor vazio")
        return self._executar(_CYPHER_VETORIAL, {"vetor": vetor, "k": k})

    def buscar_textual(self, consulta: str, k: int) -> list[ChunkEncontrado]:
        """Busca os ``k`` chunks com maior pontuacao BM25 para a consulta.

        A consulta passa por :func:`escapar_lucene` antes de ir ao indice,
        entao pode ser a pergunta do usuario sem tratamento.

        Parameters
        ----------
        consulta : str
            Texto da busca.
        k : int
            Quantidade maxima de chunks a devolver. Deve ser >= 1.

        Returns
        -------
        list of ChunkEncontrado
            Chunks em ordem decrescente de BM25. Lista vazia se a consulta
            nao tiver termos.

        Raises
        ------
        ValueError
            Se ``k`` for menor que 1.
        """
        if k < 1:
            raise ValueError("k deve ser >= 1")
        segura = escapar_lucene(consulta)
        if not segura:
            return []
        return self._executar(_CYPHER_TEXTUAL, {"consulta": segura, "k": k})

    def _executar(self, cypher: str, parametros: dict) -> list[ChunkEncontrado]:
        """Executa uma consulta de busca e converte as linhas.

        Parameters
        ----------
        cypher : str
            Consulta com ``SEARCH`` que devolve as colunas de ``_RETORNO``.
        parametros : dict
            Parametros da consulta.

        Returns
        -------
        list of ChunkEncontrado
            Um item por linha, na ordem devolvida pelo banco.
        """
        registros = self._driver.execute_query(
            cypher, parameters_=parametros, database_=self._database
        ).records
        return [
            ChunkEncontrado(
                id=r["id"],
                documento_id=r["documento_id"],
                documento_nome=r["documento_nome"],
                indice=int(r["indice"]),
                texto=r["texto"],
                n_tokens=int(r["n_tokens"] or 0),
                score=float(r["score"]),
            )
            for r in registros
        ]
