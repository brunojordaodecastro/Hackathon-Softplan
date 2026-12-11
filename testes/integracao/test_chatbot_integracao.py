"""Integracao do chatbot: Ollama (OLMoE) em portugues, RAG ponta a ponta e API HTTP.

As respostas do modelo variam; os testes conferem o que precisa valer
sempre: idioma portugues, uso do trecho certo, fontes e limites de contexto.
"""

import pytest
from fastapi.testclient import TestClient

from backend.api.app import create_app
from backend.busca.config import ConfigBusca
from backend.busca.fabrica import criar_servico_busca
from backend.busca.servico import ResultadoBusca
from backend.chatbot.agente import AgenteChat
from backend.chatbot.idioma import parece_portugues, pontuacao_idiomas
from backend.chatbot.prompts import montar_mensagens


class BuscaVazia:
    """Busca sem documentos, para testar so o modelo de chat."""

    def buscar(self, pergunta):
        return ResultadoBusca(pergunta=pergunta)

    def status_servicos(self):
        return {}


@pytest.fixture(scope="module")
def agente_rag(
    driver,
    config_neo4j,
    config_busca,
    config_chat,
    ollama,
    reranker_rapido,
    llama_embedding,
    documentos_fatos,
):
    config = ConfigBusca(**{**config_busca.__dict__, "usar_rerank_denso": False})
    busca = criar_servico_busca(driver, config, database=config_neo4j.database)
    return AgenteChat(busca, ollama, config_chat)


def test_ollama_responde_o_modelo_olmoe(ollama, config_chat):
    r = ollama.conversar(montar_mensagens("Diga apenas: olá.", ""), config_chat.num_ctx, 30, 0.0)
    assert r.texto and r.modelo == config_chat.modelo
    assert r.tokens_prompt > 0 and r.tokens_resposta > 0


@pytest.mark.parametrize(
    "pergunta",
    [
        "Oi, tudo bem? Quem é você?",
        "What is a graph database?",
        "¿Qué es una base de datos?",
    ],
)
def test_chatbot_responde_em_portugues_mesmo_em_outro_idioma(ollama, config_chat, pergunta):
    agente = AgenteChat(BuscaVazia(), ollama, config_chat)

    r = agente.responder(pergunta)

    assert parece_portugues(r.resposta), (r.resposta, pontuacao_idiomas(r.resposta))
    assert not any("nao respondeu em portugues" in a for a in r.avisos)


def test_rag_ponta_a_ponta_usa_o_trecho_certo(agente_rag, documentos_fatos):
    r = agente_rag.responder("Qual banco de dados armazena os chunks e os vetores do projeto?")

    assert parece_portugues(r.resposta), r.resposta
    assert "neo4j" in r.resposta.lower(), r.resposta
    assert r.contexto[0].fonte == "neo4j.md, trecho 1"
    assert r.n_recuperados >= len(r.contexto) >= 1
    assert r.tokens_prompt + r.tokens_resposta < agente_rag.config.num_ctx
    assert {"busca", "chat", "busca_rerank_rapido"} <= set(r.tempos_s)
    assert r.avisos == []


def test_rag_responde_porta_do_embedding(agente_rag, documentos_fatos):
    r = agente_rag.responder("Em que porta atende o servidor de embedding?")

    assert parece_portugues(r.resposta), r.resposta
    assert "8084" in r.resposta, r.resposta
    assert r.contexto[0].fonte == "porta.md, trecho 1"


def test_rag_lembra_da_conversa_na_mesma_sessao(agente_rag, documentos_fatos):
    agente_rag.responder("Qual banco de dados armazena os vetores do projeto?", sessao="memoria")

    historico = agente_rag.historico.obter("memoria")

    assert len(historico) == 1 and "neo4j" in historico[0][1].lower()


def test_api_ponta_a_ponta(documentos_fatos, ollama, reranker_rapido, config_chat):
    with TestClient(create_app()) as cliente:
        saude = cliente.get("/api/health").json()
        modelos = cliente.get("/api/models").json()
        r = cliente.post(
            "/api/chat",
            json={
                "model": "ollmoe",
                "message": "Qual banco de dados guarda os vetores do projeto?",
                "session_id": "teste-api",
            },
        )

    assert saude["servicos"]["neo4j"] and saude["servicos"]["chat"]
    assert saude["servicos"]["rerank_rapido"] and saude["servicos"]["embedding"]
    assert "rerank_denso" not in saude["servicos"]  # modo demo
    assert modelos[0] == {"name": config_chat.modelo}
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert parece_portugues(corpo["answer"]), corpo["answer"]
    assert "neo4j" in corpo["answer"].lower()
    assert corpo["context"][0]["source"] == "neo4j.md, trecho 1"
    assert corpo["model"] == config_chat.modelo
    assert corpo["retrieved"] >= 1
