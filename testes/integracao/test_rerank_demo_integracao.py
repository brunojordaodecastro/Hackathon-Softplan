"""Integracao do fluxo de rerank do modo demo: Neo4j -> RRF -> reranker 0.6B -> 10 chunks.

Usa o Neo4j, o embedding e o reranker 0.6B reais. O reranker 8B nao e
usado: a URL dele aponta para uma porta fechada para provar que o modo demo
nao depende dele.
"""

import pytest

from backend.busca.config import ConfigBusca
from backend.busca.fabrica import criar_servico_busca
from backend.chatbot.prompts import montar_contexto


@pytest.fixture(scope="module")
def config_demo(config_busca):
    return ConfigBusca(
        **{
            **config_busca.__dict__,
            "candidatos": 100,
            "top_rapido": 20,
            "top_final": 10,
            "usar_rerank_denso": False,
            "rerank_denso_url": "http://127.0.0.1:1",
        }
    )


@pytest.fixture(scope="module")
def servico_demo(driver, config_neo4j, config_demo, reranker_rapido, llama_embedding):
    return criar_servico_busca(driver, config_demo, database=config_neo4j.database)


def test_reranker_rapido_real_coloca_o_relevante_em_primeiro(reranker_rapido, fatos):
    documentos = [fatos["cafe"], fatos["neo4j"], fatos["futebol"], fatos["chuva"]]

    pares = reranker_rapido.reranquear("Qual banco de dados guarda os vetores?", documentos)

    assert pares[0][0] == 1
    notas = [nota for _, nota in pares]
    assert notas == sorted(notas, reverse=True)
    assert all(0.0 <= n <= 1.0 for n in notas)
    assert notas[0] > 0.5 > notas[-1]


def test_status_do_modo_demo_nao_inclui_o_8b(servico_demo):
    assert servico_demo.status_servicos() == {"embedding": True, "rerank_rapido": True}


@pytest.mark.parametrize(
    "pergunta, esperado",
    [
        ("Qual banco de dados guarda os vetores do projeto?", "neo4j"),
        ("Em que porta roda o servidor de embedding?", "porta"),
        ("Qual algoritmo ordena os resultados do índice de texto?", "bm25"),
        ("O que tem no café da manhã da cantina?", "cafe"),
    ],
)
def test_fluxo_demo_entrega_chunks_ordenados_pelo_06b(
    servico_demo, config_demo, documentos_fatos, pergunta, esperado
):
    r = servico_demo.buscar(pergunta)

    assert r.completa, r.avisos
    assert r.etapas == ["vetorial", "bm25", "rrf", "rerank_rapido"]
    assert set(r.tempos_s) == {"vetorial", "bm25", "rerank_rapido"}
    assert 1 <= len(r.chunks) <= config_demo.top_final
    assert r.n_candidatos <= config_demo.candidatos
    assert r.chunks[0].documento_id == documentos_fatos[esperado]
    assert [c.posicao for c in r.chunks] == list(range(1, len(r.chunks) + 1))
    notas = [c.score_rerank_rapido for c in r.chunks]
    assert notas == sorted(notas, reverse=True)
    assert all(c.score_rerank_denso is None for c in r.chunks)


def test_fluxo_demo_recupera_todos_os_candidatos_ate_100(servico_demo, documentos_fatos):
    total = servico_demo._buscador.total_chunks()

    r = servico_demo.buscar("documentos do projeto")

    assert r.n_candidatos == min(total, 100)
    assert len(r.chunks) == min(r.n_candidatos, 10)


def test_saida_da_busca_vira_contexto_do_agente(servico_demo, documentos_fatos, fatos):
    r = servico_demo.buscar("Qual banco de dados guarda os vetores do projeto?")

    texto, trechos = montar_contexto(r.chunks, 8000)

    assert trechos[0].fonte == "neo4j.md, trecho 1"
    assert texto.startswith("[1] Fonte: neo4j.md, trecho 1\n" + fatos["neo4j"])
    assert trechos[0].score == r.chunks[0].score_rerank_rapido


def test_fluxo_demo_degrada_sem_o_06b(driver, config_neo4j, config_demo, documentos_fatos):
    config = ConfigBusca(**{**config_demo.__dict__, "rerank_rapido_url": "http://127.0.0.1:1"})
    servico = criar_servico_busca(driver, config, database=config_neo4j.database)

    r = servico.buscar("Qual banco de dados guarda os vetores do projeto?")

    assert not r.completa
    assert "rerank_rapido" not in r.etapas
    assert any("rapido-0.6B fora do ar" in a for a in r.avisos)
    assert 1 <= len(r.chunks) <= 10
    assert all(c.score_rerank_rapido is None for c in r.chunks)
