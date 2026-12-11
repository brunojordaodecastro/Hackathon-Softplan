"""Integracao da busca com Neo4j, embedding e os dois rerankers reais (modo completo).

Os testes com o reranker 8B sao pulados quando ele esta fora do ar (no modo
demo ele fica desligado). O modo demo, so com o 0.6B, esta em
``test_rerank_demo_integracao.py``. Os documentos de teste vem da fixture
``documentos_fatos`` do ``conftest.py``.
"""

import pytest

from backend.busca.config import ConfigBusca
from backend.busca.fabrica import criar_servico_busca
from backend.busca.rerank import ClienteRerank
from dados.busca import BuscadorChunks


@pytest.fixture(scope="module")
def config_completa(config_busca):
    return ConfigBusca(
        **{
            **config_busca.__dict__,
            "candidatos": 30,
            "top_rapido": 6,
            "top_final": 3,
            "usar_rerank_denso": True,
        }
    )


@pytest.fixture(scope="module")
def rerankers_online(config_completa):
    rapido = ClienteRerank(config_completa.rerank_rapido_url, "rapido-0.6B")
    denso = ClienteRerank(config_completa.rerank_denso_url, "denso-8B")
    fora = [r.nome for r in (rapido, denso) if not r.online()]
    if fora:
        pytest.skip(f"Rerankers fora do ar: {fora}")
    return rapido, denso


def test_search_vetorial_e_textual_no_neo4j(
    driver, config_neo4j, cliente_embedding, documentos_fatos
):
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


@pytest.mark.parametrize(
    "pergunta, esperado",
    [
        ("Qual banco de dados guarda os vetores do projeto?", "neo4j"),
        ("Em que porta roda o servidor de embedding?", "porta"),
    ],
)
def test_busca_completa_com_os_dois_rerankers(
    driver, config_neo4j, config_completa, rerankers_online, documentos_fatos, pergunta, esperado
):
    servico = criar_servico_busca(driver, config_completa, database=config_neo4j.database)

    r = servico.buscar(pergunta)

    assert r.completa, r.avisos
    assert r.etapas == ["vetorial", "bm25", "rrf", "rerank_rapido", "rerank_denso"]
    assert 1 <= len(r.chunks) <= config_completa.top_final
    assert r.chunks[0].documento_id == documentos_fatos[esperado]
    notas = [c.score_rerank_denso for c in r.chunks]
    assert notas == sorted(notas, reverse=True)
    assert all(c.score_rerank_rapido is not None for c in r.chunks)


def test_busca_completa_degrada_quando_reranker_denso_esta_fora(
    driver, config_neo4j, config_completa, reranker_rapido, documentos_fatos
):
    config = ConfigBusca(**{**config_completa.__dict__, "rerank_denso_url": "http://127.0.0.1:1"})
    servico = criar_servico_busca(driver, config, database=config_neo4j.database)

    r = servico.buscar("Qual banco de dados guarda os vetores do projeto?")

    assert not r.completa
    assert "rerank_denso" not in r.etapas and "rerank_rapido" in r.etapas
    assert any("denso-8B fora do ar" in a for a in r.avisos)
    assert r.chunks[0].documento_id == documentos_fatos["neo4j"]
