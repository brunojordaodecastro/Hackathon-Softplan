"""Criacao do esquema (constraints e indices) do grafo de documentos.

Modelo do grafo::

    (:Documento {id, caminho, nome, n_caracteres, n_chunks, ingerido_em})
        -[:TEM_CHUNK]->
    (:Chunk {id, documento_id, indice, texto, n_tokens, embedding})
        -[:PROXIMO]->
    (:Chunk)

Indices criados:

* ``chunk_embedding``: indice vetorial (HNSW, cosseno) em ``Chunk.embedding``.
* ``chunk_texto``: indice full-text (Lucene, ranking BM25) em ``Chunk.texto``.
"""
from __future__ import annotations

from neo4j import Driver

ROTULO_DOCUMENTO = "Documento"
ROTULO_CHUNK = "Chunk"
INDICE_VETORIAL = "chunk_embedding"
INDICE_TEXTUAL = "chunk_texto"
DIMENSAO_MAXIMA = 4096
"""Maior dimensao aceita pelo indice vetorial do Neo4j."""

_COMANDOS_ESQUEMA = (
    "CREATE CONSTRAINT documento_id IF NOT EXISTS "
    "FOR (d:Documento) REQUIRE d.id IS UNIQUE",
    "CREATE CONSTRAINT chunk_id IF NOT EXISTS "
    "FOR (c:Chunk) REQUIRE c.id IS UNIQUE",
    "CREATE INDEX documento_caminho IF NOT EXISTS "
    "FOR (d:Documento) ON (d.caminho)",
    "CREATE VECTOR INDEX chunk_embedding IF NOT EXISTS "
    "FOR (c:Chunk) ON (c.embedding) "
    "OPTIONS {indexConfig: {`vector.dimensions`: $dimensao, "
    "`vector.similarity_function`: 'cosine'}}",
    "CREATE FULLTEXT INDEX chunk_texto IF NOT EXISTS "
    "FOR (c:Chunk) ON EACH [c.texto] "
    "OPTIONS {indexConfig: {`fulltext.analyzer`: $analisador}}",
)


class ErroEsquema(RuntimeError):
    """O esquema existente no banco e incompativel com a configuracao."""


def criar_esquema(
    driver: Driver,
    dimensao: int,
    analisador: str = "brazilian",
    database: str | None = None,
    timeout_s: int = 300,
) -> None:
    """Cria constraints e indices do grafo de documentos, se ainda nao existirem.

    A funcao e idempotente: pode ser chamada a cada inicializacao. Ela
    espera os indices ficarem online e confere se a dimensao do indice
    vetorial existente e a mesma do modelo de embedding.

    Parameters
    ----------
    driver : neo4j.Driver
        Driver conectado ao Neo4j.
    dimensao : int
        Dimensao dos vetores do modelo de embedding (4096 para o
        Qwen3-Embedding-8B). Deve estar entre 1 e 4096.
    analisador : str, optional
        Analisador Lucene do indice full-text. O padrao ``"brazilian"``
        aplica stemming e stop words do portugues do Brasil.
    database : str or None, optional
        Banco de destino. ``None`` usa o banco padrao.
    timeout_s : int, optional
        Tempo maximo, em segundos, para esperar os indices ficarem online.

    Returns
    -------
    None

    Raises
    ------
    ValueError
        Se ``dimensao`` estiver fora do intervalo aceito.
    ErroEsquema
        Se o indice vetorial ja existir com outra dimensao. Nesse caso e
        preciso remover o indice (e os chunks antigos) antes de trocar de
        modelo.
    """
    if not 1 <= dimensao <= DIMENSAO_MAXIMA:
        raise ValueError(f"dimensao deve estar entre 1 e {DIMENSAO_MAXIMA}, recebido {dimensao}")

    parametros = {"dimensao": dimensao, "analisador": analisador}
    for comando in _COMANDOS_ESQUEMA:
        driver.execute_query(comando, parameters_=parametros, database_=database)
    driver.execute_query("CALL db.awaitIndexes($t)", parameters_={"t": timeout_s}, database_=database)

    atual = dimensao_indice_vetorial(driver, database=database)
    if atual != dimensao:
        raise ErroEsquema(
            f"O indice '{INDICE_VETORIAL}' tem dimensao {atual}, mas o modelo usa {dimensao}. "
            f"Remova o indice com 'DROP INDEX {INDICE_VETORIAL}' e reingira os documentos."
        )


def dimensao_indice_vetorial(driver: Driver, database: str | None = None) -> int | None:
    """Consulta a dimensao configurada no indice vetorial dos chunks.

    Parameters
    ----------
    driver : neo4j.Driver
        Driver conectado ao Neo4j.
    database : str or None, optional
        Banco de destino. ``None`` usa o banco padrao.

    Returns
    -------
    int or None
        Dimensao do indice ``chunk_embedding``, ou ``None`` se ele nao existir.
    """
    registros = driver.execute_query(
        "SHOW VECTOR INDEXES YIELD name, options WHERE name = $nome "
        "RETURN options.indexConfig['vector.dimensions'] AS dimensao",
        parameters_={"nome": INDICE_VETORIAL},
        database_=database,
    ).records
    return int(registros[0]["dimensao"]) if registros else None
