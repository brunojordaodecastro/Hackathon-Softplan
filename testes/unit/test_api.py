"""Testes unitarios da API FastAPI com agente e Ollama falsos."""

import pytest
from fastapi.testclient import TestClient

from backend.api.app import create_app
from backend.chatbot.agente import RespostaAgente
from backend.chatbot.config import ConfigChat
from backend.chatbot.ollama import ErroChat
from backend.chatbot.prompts import TrechoContexto

PADRAO = "hf.co/allenai/OLMoE-1B-7B-0125-Instruct-GGUF:Q4_K_M"


class AgenteFalso:
    def __init__(self, falhar=False):
        self.falhar = falhar
        self.chamadas = []
        self.config = ConfigChat()

    def status_servicos(self):
        return {"embedding": True, "rerank_rapido": True, "chat": not self.falhar}

    def responder(self, pergunta, sessao="padrao", modelo=None):
        self.chamadas.append((pergunta, sessao, modelo))
        if self.falhar:
            raise ErroChat("ollama fora")
        trecho = TrechoContexto(
            1, "neo4j.md, trecho 1", "O Neo4j guarda os vetores.", False, "d:0", 0.97
        )
        return RespostaAgente(
            resposta="O Neo4j guarda os vetores [1].",
            contexto=[trecho],
            n_recuperados=10,
            modelo=modelo,
            avisos=["aviso de teste"],
            tempos_s={"busca": 1.23456, "chat": 2.0},
        )


class OllamaFalso:
    def __init__(self, modelos=(PADRAO, "qwen3-embedding:8b-q4_K_M", "llama3:8b"), falhar=False):
        self._modelos, self.falhar = list(modelos), falhar

    def modelos(self):
        if self.falhar:
            raise ErroChat("fora")
        return self._modelos


@pytest.fixture
def api():
    agente = AgenteFalso()
    with TestClient(create_app(agente=agente, ollama=OllamaFalso())) as cliente:
        yield cliente, agente


def test_chat_segue_o_contrato_do_frontend(api):
    cliente, agente = api
    r = cliente.post(
        "/api/chat", json={"model": PADRAO, "message": "Qual banco?", "session_id": "s1"}
    )
    assert r.status_code == 200
    corpo = r.json()
    assert corpo["answer"] == "O Neo4j guarda os vetores [1]."
    assert corpo["context"] == [
        {"source": "neo4j.md, trecho 1", "text": "O Neo4j guarda os vetores.", "score": 0.97}
    ]
    assert corpo["model"] == PADRAO and corpo["retrieved"] == 10
    assert corpo["warnings"] == ["aviso de teste"]
    assert corpo["timings"] == {"busca": 1.235, "chat": 2.0}
    assert agente.chamadas == [("Qual banco?", "s1", PADRAO)]


def test_modelo_desconhecido_usa_o_padrao(api):
    cliente, agente = api
    cliente.post("/api/chat", json={"model": "ollmoe", "message": "oi"})  # padrao do Chat.jsx
    cliente.post("/api/chat", json={"model": "llama3:8b", "message": "oi"})
    cliente.post("/api/chat", json={"message": "oi"})
    assert [c[2] for c in agente.chamadas] == [PADRAO, "llama3:8b", PADRAO]


def test_sem_session_id_cada_pedido_e_uma_sessao_nova(api):
    cliente, agente = api
    cliente.post("/api/chat", json={"message": "oi"})
    cliente.post("/api/chat", json={"message": "oi"})
    sessoes = [c[1] for c in agente.chamadas]
    assert sessoes[0] != sessoes[1] and all(s.startswith("anonima-") for s in sessoes)


@pytest.mark.parametrize(
    "corpo", [{"message": ""}, {"message": "   "}, {}, {"message": "x" * 4001}]
)
def test_mensagem_invalida_da_422(api, corpo):
    cliente, agente = api
    assert cliente.post("/api/chat", json=corpo).status_code == 422
    assert agente.chamadas == []


def test_ollama_fora_do_ar_da_503():
    with TestClient(create_app(agente=AgenteFalso(falhar=True), ollama=OllamaFalso())) as cliente:
        r = cliente.post("/api/chat", json={"message": "oi"})
    assert r.status_code == 503 and "indisponivel" in r.json()["detail"]


def test_models_lista_so_modelos_de_chat_com_padrao_primeiro(api):
    cliente, _ = api
    assert cliente.get("/api/models").json() == [{"name": PADRAO}, {"name": "llama3:8b"}]


def test_models_com_ollama_fora_devolve_o_padrao():
    app = create_app(agente=AgenteFalso(), ollama=OllamaFalso(falhar=True))
    with TestClient(app) as cliente:
        assert cliente.get("/api/models").json() == [{"name": PADRAO}]


def test_health(api):
    cliente, _ = api
    assert cliente.get("/api/health").json() == {
        "ok": True,
        "servicos": {"embedding": True, "rerank_rapido": True, "chat": True},
    }


def test_agente_sem_ollama_e_rejeitado():
    with pytest.raises(ValueError):
        create_app(agente=AgenteFalso())


# ------------------------------------------------------------------ documentos


@pytest.fixture
def api_docs(tmp_path):
    from backend.ingestao.documentos import ConfigDocumentos, GerenciadorDocumentos
    from testes.unit.test_documentos import PipelineFalso, RepoFalso

    repo = RepoFalso()
    pipeline = PipelineFalso(repo)
    config = ConfigDocumentos(pasta=tmp_path / "docs", max_documentos=2, max_bytes=100)
    ger = GerenciadorDocumentos(pipeline, repo, config)
    app = create_app(agente=AgenteFalso(), ollama=OllamaFalso(), documentos=ger)
    with TestClient(app) as cliente:
        yield cliente, repo, config.pasta, pipeline


def test_documentos_fluxo_do_frontend(api_docs):
    cliente, repo, pasta, _ = api_docs
    assert cliente.get("/api/documents").json() == []

    r = cliente.post(
        "/api/documents", files={"file": ("relatório.pdf", b"conteudo", "application/pdf")}
    )

    assert r.status_code == 201, r.text
    doc = r.json()
    assert set(doc) == {"id", "name", "size", "uploaded_at", "chunks"}
    assert (doc["name"], doc["size"], doc["chunks"]) == ("relatório.pdf", 8, 2)
    assert cliente.get("/api/documents").json() == [doc]
    assert (pasta / "relatório.pdf").exists()

    assert cliente.delete(f"/api/documents/{doc['id']}").status_code == 204
    assert cliente.get("/api/documents").json() == []
    assert not (pasta / "relatório.pdf").exists()


def test_documento_repetido_responde_200(api_docs):
    cliente, *_ = api_docs
    arquivo = {"file": ("a.csv", b"x,y\n1,2", "text/csv")}
    assert cliente.post("/api/documents", files=arquivo).status_code == 201
    assert cliente.post("/api/documents", files=arquivo).status_code == 200


@pytest.mark.parametrize(
    "arquivo, status, trecho",
    [
        (("planilha.xlsx", b"x"), 422, "nao permitido"),
        (("vazio.pdf", b""), 422, "vazio"),
        (("sem_texto.pdf", b"   "), 422, "Nenhum texto"),
        (("grande.pdf", b"x" * 101), 413, "limite"),
    ],
)
def test_documento_invalido(api_docs, arquivo, status, trecho):
    cliente, repo, *_ = api_docs
    r = cliente.post("/api/documents", files={"file": arquivo})
    assert r.status_code == status and trecho in r.json()["detail"]
    assert repo.docs == {}


def test_limite_de_documentos_responde_409(api_docs):
    cliente, *_ = api_docs
    for i in range(2):
        cliente.post("/api/documents", files={"file": (f"d{i}.pdf", f"c{i}".encode())})
    r = cliente.post("/api/documents", files={"file": ("d2.pdf", b"c2")})
    assert r.status_code == 409 and "Limite" in r.json()["detail"]


def test_embedding_fora_responde_503(api_docs):
    cliente, _, _, pipeline = api_docs
    pipeline.erro = RuntimeError("embedding fora")
    r = cliente.post("/api/documents", files={"file": ("a.pdf", b"x")})
    assert r.status_code == 503 and "embedding fora" in r.json()["detail"]


def test_remover_inexistente_responde_404(api_docs):
    cliente, *_ = api_docs
    assert cliente.delete("/api/documents/nao-existe").status_code == 404


def test_sem_gerenciador_documentos_respondem_503(api):
    cliente, _ = api
    assert cliente.get("/api/documents").status_code == 503
    assert cliente.post("/api/documents", files={"file": ("a.pdf", b"x")}).status_code == 503
