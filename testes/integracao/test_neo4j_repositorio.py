"""Integracao da camada de dados com o Neo4j real (sem llama-server)."""

import math
import uuid

import pytest

from dados.esquema import (
    INDICE_TEXTUAL,
    INDICE_VETORIAL,
    ErroEsquema,
    criar_esquema,
    dimensao_indice_vetorial,
)
from dados.modelos import Chunk, Documento
from dados.repositorio import RepositorioDocumentos


def vetor_unitario(dimensao, posicao):
    """Vetor com 1.0 em ``posicao`` e 0.0 no resto (vetores ortogonais entre si).

    Parameters
    ----------
    dimensao : int
        Tamanho do vetor.
    posicao : int
        Indice que recebe 1.0.

    Returns
    -------
    list of float
        Vetor de norma 1.
    """
    v = [0.0] * dimensao
    v[posicao] = 1.0
    return v


@pytest.fixture
def repo(driver, config_neo4j):
    return RepositorioDocumentos(driver, database=config_neo4j.database, tamanho_lote=2)


@pytest.fixture
def documento_teste(repo, config_ingestao):
    """Documento de teste com 3 chunks; e removido do banco ao final."""
    doc_id = f"teste-{uuid.uuid4()}"
    doc = Documento(doc_id, f"/teste/{doc_id}.txt", f"{doc_id}.txt", "abc")
    dim = config_ingestao.embedding_dim
    chunks = [
        Chunk(f"{doc_id}:{i}", doc_id, i, f"texto {i} sobre ingestão", 5, vetor_unitario(dim, i))
        for i in range(3)
    ]
    yield doc, chunks
    repo.remover(caminho=doc.caminho)
    repo.remover(documento_id=doc.id)


def test_esquema_cria_indices_e_e_idempotente(driver, config_ingestao, config_neo4j):
    criar_esquema(driver, config_ingestao.embedding_dim, database=config_neo4j.database)
    nomes = {r["name"] for r in driver.execute_query("SHOW INDEXES YIELD name").records}
    assert {INDICE_VETORIAL, INDICE_TEXTUAL, "documento_id", "chunk_id"} <= nomes
    assert dimensao_indice_vetorial(driver, config_neo4j.database) == config_ingestao.embedding_dim


def test_esquema_detecta_dimensao_incompativel(driver, config_ingestao, config_neo4j):
    with pytest.raises(ErroEsquema, match="dimensao"):
        criar_esquema(driver, config_ingestao.embedding_dim - 1, database=config_neo4j.database)


def test_salvar_grava_documento_chunks_e_relacionamentos(driver, repo, documento_teste):
    doc, chunks = documento_teste
    assert not repo.documento_existe(doc.id)

    assert repo.salvar(doc, chunks) == 3

    assert repo.documento_existe(doc.id)
    assert repo.contar_chunks(doc.id) == 3
    ordem = driver.execute_query(
        "MATCH p = (:Chunk {id: $primeiro})-[:PROXIMO*]->(ultimo:Chunk) "
        "WHERE NOT (ultimo)-[:PROXIMO]->() "
        "RETURN [n IN nodes(p) | n.indice] AS indices",
        parameters_={"primeiro": chunks[0].id},
    ).records[0]["indices"]
    assert ordem == [0, 1, 2]
    meta = driver.execute_query(
        "MATCH (d:Documento {id: $id}) "
        "RETURN d.n_chunks AS n, d.nome AS nome, d.ingerido_em IS NOT NULL AS data",
        parameters_={"id": doc.id},
    ).records[0]
    assert (meta["n"], meta["nome"], meta["data"]) == (3, doc.nome, True)


def test_embedding_gravado_e_encontrado_pelo_indice_vetorial(
    driver, repo, documento_teste, config_ingestao
):
    doc, chunks = documento_teste
    repo.salvar(doc, chunks)

    registros = driver.execute_query(
        "CALL db.index.vector.queryNodes($indice, 50, $v) YIELD node, score "
        "WHERE node.documento_id = $doc RETURN node.indice AS indice, score",
        parameters_={
            "indice": INDICE_VETORIAL,
            "v": vetor_unitario(config_ingestao.embedding_dim, 1),
            "doc": doc.id,
        },
    ).records

    assert registros, "o chunk deveria ser encontrado pelo indice vetorial"
    assert registros[0]["indice"] == 1
    assert math.isclose(registros[0]["score"], 1.0, rel_tol=1e-6)


def test_texto_encontrado_pelo_indice_fulltext(driver, repo, documento_teste):
    doc, chunks = documento_teste
    repo.salvar(doc, chunks)

    registros = driver.execute_query(
        "CALL db.index.fulltext.queryNodes($indice, 'ingestao') YIELD node "
        "WHERE node.documento_id = $doc RETURN count(node) AS n",
        parameters_={"indice": INDICE_TEXTUAL, "doc": doc.id},
    ).records

    # o analisador "brazilian" remove acentos e aplica stemming: "ingestao" acha "ingestão"
    assert registros[0]["n"] == 3


def test_salvar_mesmo_caminho_substitui_versao_anterior(
    driver, repo, documento_teste, config_ingestao
):
    doc, chunks = documento_teste
    repo.salvar(doc, chunks)
    novo = Documento(f"{doc.id}-v2", doc.caminho, doc.nome, "novo")
    novos_chunks = [
        Chunk(
            f"{novo.id}:0",
            novo.id,
            0,
            "versao nova",
            2,
            vetor_unitario(config_ingestao.embedding_dim, 9),
        )
    ]

    repo.salvar(novo, novos_chunks)

    try:
        assert not repo.documento_existe(doc.id)
        restantes = driver.execute_query(
            "MATCH (c:Chunk) WHERE c.documento_id = $id RETURN count(c) AS n",
            parameters_={"id": doc.id},
        ).records[0]["n"]
        assert restantes == 0, "chunks da versao antiga deveriam ter sido apagados"
        assert repo.contar_chunks(novo.id) == 1
    finally:
        repo.remover(documento_id=novo.id)


def test_remover_apaga_documento_e_chunks(driver, repo, documento_teste):
    doc, chunks = documento_teste
    repo.salvar(doc, chunks)

    assert repo.remover(documento_id=doc.id) == 1

    assert not repo.documento_existe(doc.id)
    n = driver.execute_query(
        "MATCH (c:Chunk) WHERE c.documento_id = $id RETURN count(c) AS n",
        parameters_={"id": doc.id},
    ).records[0]["n"]
    assert n == 0
