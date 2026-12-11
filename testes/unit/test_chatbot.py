"""Testes unitarios do chatbot: idioma, prompt, cliente Ollama, historico e agente."""

import json

import httpx
import pytest

from backend.busca.servico import ChunkRanqueado, ResultadoBusca
from backend.chatbot.agente import AgenteChat
from backend.chatbot.config import ConfigChat
from backend.chatbot.historico import HistoricoSessoes
from backend.chatbot.idioma import parece_portugues
from backend.chatbot.ollama import ClienteOllama, ErroChat, RespostaChat
from backend.chatbot.prompts import (
    LEMBRETE,
    REFORCO,
    SEM_TRECHOS,
    SISTEMA,
    calcular_orcamento_chars,
    montar_contexto,
    montar_mensagens,
)


def ranqueado(i, texto=None, nome="doc.md", rapido=None, denso=None):
    return ChunkRanqueado(
        posicao=i + 1,
        id=f"d:{i}",
        documento_id="d",
        documento_nome=nome,
        indice=i,
        texto=texto if texto is not None else f"conteudo do trecho {i}",
        n_tokens=10,
        score_vetorial=None,
        score_bm25=None,
        score_rrf=0.1,
        score_rerank_rapido=0.9 - i / 100 if rapido is None else rapido,
        score_rerank_denso=denso,
    )


# --------------------------------------------------------------------- idioma


@pytest.mark.parametrize(
    "texto",
    [
        "O Neo4j armazena os chunks e os vetores do projeto.",
        "O servidor de embedding roda na porta 8084.",
        "Olá! Sou um assistente e posso ajudar com perguntas sobre os documentos.",
        "Não encontrei essa informação nos documentos.",
        "OK",
        "8084",
    ],
)
def test_reconhece_portugues(texto):
    assert parece_portugues(texto)


@pytest.mark.parametrize(
    "texto",
    [
        "OK. ¿En qué puedo ayudarte hoy?",
        "Hola, soy un asistente y puedo ayudar con los documentos.",
        "Hello! I am an assistant and I can help you with the documents.",
        "The embedding server is running on port 8084.",
    ],
)
def test_reconhece_outros_idiomas(texto):
    assert not parece_portugues(texto)


# --------------------------------------------------------------------- prompt


def test_sistema_exige_portugues_e_uso_dos_trechos():
    assert "português do Brasil" in SISTEMA
    assert "Nunca responda em espanhol nem em inglês" in SISTEMA
    assert "não encontrou" in SISTEMA


def test_contexto_numera_em_ordem_e_cita_fonte():
    texto, trechos = montar_contexto([ranqueado(0, nome="a.md"), ranqueado(1, nome="b.md")], 10_000)
    assert [t.numero for t in trechos] == [1, 2]
    assert texto.index("[1] Fonte: a.md, trecho 1") < texto.index("[2] Fonte: b.md, trecho 2")
    assert "conteudo do trecho 0" in texto
    assert not any(t.truncado for t in trechos)
    assert trechos[0].score == pytest.approx(0.9)


def test_contexto_respeita_orcamento_e_corta_o_ultimo_trecho():
    chunks = [ranqueado(i, texto="palavra " * 500) for i in range(10)]  # 4000 chars cada
    texto, trechos = montar_contexto(chunks, 6000)
    assert len(texto) <= 6000
    assert len(trechos) == 2
    assert not trechos[0].truncado and trechos[1].truncado
    assert trechos[1].texto.endswith("[...]")


def test_primeiro_trecho_sempre_entra_mesmo_sem_espaco():
    _, trechos = montar_contexto([ranqueado(0, texto="x " * 1000)], 0)
    assert len(trechos) == 1 and trechos[0].truncado


def test_contexto_vazio():
    assert montar_contexto([], 5000) == ("", [])


def test_score_usa_denso_quando_existe():
    _, trechos = montar_contexto([ranqueado(0, rapido=0.5, denso=0.8)], 5000)
    assert trechos[0].score == 0.8


def test_mensagens_tem_sistema_historico_e_lembrete():
    msgs = montar_mensagens("Qual banco?", "[1] Fonte: a.md\nNeo4j", [("oi", "Olá!")])
    assert msgs[0] == {"role": "system", "content": SISTEMA}
    assert msgs[1:3] == [
        {"role": "user", "content": "oi"},
        {"role": "assistant", "content": "Olá!"},
    ]
    final = msgs[-1]["content"]
    assert msgs[-1]["role"] == "user"
    assert "Neo4j" in final and "Pergunta: Qual banco?" in final and final.endswith(LEMBRETE)


def test_mensagens_sem_trechos_e_com_reforco():
    final = montar_mensagens("p", "", reforco=True)[-1]["content"]
    assert SEM_TRECHOS in final and final.endswith(REFORCO)


def test_orcamento_cabe_na_janela_do_modelo():
    cfg = ConfigChat()
    orcamento = calcular_orcamento_chars(cfg, "pergunta", [])
    prompt_estimado = (orcamento + len(SISTEMA) + 200) / cfg.chars_por_token
    assert orcamento > 0
    assert prompt_estimado + cfg.max_tokens_resposta < cfg.num_ctx
    assert calcular_orcamento_chars(cfg, "pergunta", [("p" * 500, "r" * 500)]) < orcamento


# --------------------------------------------------------------------- config


def test_config_chat_valida_limites():
    with pytest.raises(ValueError, match="1024"):
        ConfigChat(num_ctx=1500, max_tokens_resposta=600)
    with pytest.raises(ValueError, match="temperatura"):
        ConfigChat(temperatura=3)


def test_config_chat_le_ambiente(monkeypatch, tmp_path):
    monkeypatch.setenv("CHAT_MODEL", "outro:1b")
    monkeypatch.setenv("CHAT_NUM_CTX", "8192")
    monkeypatch.setenv("OLLAMA_URL", "http://x:1/")
    cfg = ConfigChat.do_ambiente(tmp_path / "inexistente.env")
    assert (cfg.modelo, cfg.num_ctx, cfg.ollama_url) == ("outro:1b", 8192, "http://x:1")


# ------------------------------------------------------------- cliente Ollama


def cliente(responder):
    return httpx.Client(transport=httpx.MockTransport(responder))


def test_ollama_envia_opcoes_e_le_metricas():
    def responder(req):
        corpo = json.loads(req.content)
        assert req.url.path == "/api/chat"
        assert corpo["model"] == "m" and corpo["stream"] is False
        assert corpo["options"] == {"num_ctx": 4096, "num_predict": 100, "temperature": 0.2}
        assert corpo["messages"] == [{"role": "user", "content": "oi"}]
        return httpx.Response(
            200,
            json={
                "message": {"role": "assistant", "content": "  Olá!  "},
                "done_reason": "stop",
                "prompt_eval_count": 12,
                "eval_count": 3,
            },
        )

    r = ClienteOllama("http://o", "m", cliente=cliente(responder)).conversar(
        [{"role": "user", "content": "oi"}], num_ctx=4096, max_tokens=100, temperatura=0.2
    )
    assert (r.texto, r.tokens_prompt, r.tokens_resposta, r.motivo_fim, r.modelo) == (
        "Olá!",
        12,
        3,
        "stop",
        "m",
    )


def test_ollama_usa_modelo_informado():
    def responder(req):
        assert json.loads(req.content)["model"] == "outro"
        return httpx.Response(200, json={"message": {"content": "ok"}})

    r = ClienteOllama("http://o", "m", cliente=cliente(responder)).conversar(
        [{"role": "user", "content": "x"}], 4096, 10, 0.0, modelo="outro"
    )
    assert r.modelo == "outro"


@pytest.mark.parametrize(
    "resposta, trecho",
    [
        (httpx.Response(404, json={"error": "model not found"}), "404"),
        (httpx.Response(200, json={"message": {"content": "   "}}), "vazia"),
        (httpx.Response(200, json={"sem": "message"}), "Falha"),
    ],
)
def test_ollama_erros_viram_erro_chat(resposta, trecho):
    oll = ClienteOllama("http://o", "m", cliente=cliente(lambda req: resposta))
    with pytest.raises(ErroChat, match=trecho):
        oll.conversar([{"role": "user", "content": "x"}], 4096, 10, 0.0)


def test_ollama_lista_modelos_e_online():
    def responder(req):
        if req.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "a"}, {"name": "b"}]})
        return httpx.Response(200, json={"version": "0.40"})

    oll = ClienteOllama("http://o", "m", cliente=cliente(responder))
    assert oll.modelos() == ["a", "b"] and oll.online()

    def recusar(req):
        raise httpx.ConnectError("recusado")

    fora = ClienteOllama("http://o", "m", cliente=cliente(recusar))
    assert not fora.online()
    with pytest.raises(ErroChat):
        fora.modelos()


# ------------------------------------------------------------------ historico


def test_historico_guarda_ultimos_turnos_e_corta_resposta():
    h = HistoricoSessoes(max_turnos=2, max_chars_resposta=5)
    for i in range(3):
        h.adicionar("s", f"p{i}", f"resposta {i}")
    assert h.obter("s") == [("p1", "respo"), ("p2", "respo")]
    assert h.obter("outra") == []
    h.limpar("s")
    assert h.obter("s") == []


def test_historico_descarta_sessao_menos_usada():
    h = HistoricoSessoes(max_turnos=1, max_sessoes=2)
    h.adicionar("a", "p", "r")
    h.adicionar("b", "p", "r")
    h.obter("a")
    h.adicionar("c", "p", "r")
    assert h.obter("b") == [] and h.obter("a") and h.obter("c")


def test_historico_desligado():
    h = HistoricoSessoes(max_turnos=0)
    h.adicionar("s", "p", "r")
    assert h.obter("s") == []


# ---------------------------------------------------------------------- agente


class BuscaFalsa:
    def __init__(self, chunks=(), avisos=(), falhar=False):
        self.chunks, self.avisos, self.falhar = list(chunks), list(avisos), falhar
        self.perguntas = []

    def buscar(self, pergunta):
        self.perguntas.append(pergunta)
        if self.falhar:
            raise RuntimeError("neo4j fora")
        return ResultadoBusca(
            pergunta=pergunta,
            chunks=self.chunks,
            avisos=self.avisos,
            tempos_s={"rerank_rapido": 1.5},
        )

    def status_servicos(self):
        return {"embedding": True, "rerank_rapido": True}


class ChatFalso:
    modelo = "olmoe"

    def __init__(self, respostas=("Olá! Posso ajudar com os documentos.",), falhar=False):
        self.respostas, self.falhar = list(respostas), falhar
        self.chamadas = []

    def online(self):
        return True

    def conversar(self, mensagens, num_ctx, max_tokens, temperatura, modelo=None):
        self.chamadas.append(
            {
                "mensagens": mensagens,
                "num_ctx": num_ctx,
                "max_tokens": max_tokens,
                "temperatura": temperatura,
                "modelo": modelo,
            }
        )
        if self.falhar:
            raise ErroChat("ollama fora")
        texto = self.respostas[min(len(self.chamadas), len(self.respostas)) - 1]
        return RespostaChat(texto, modelo or self.modelo, 100, 20, "stop", 0.1)


def test_agente_responde_com_os_trechos_da_busca():
    busca = BuscaFalsa([ranqueado(0, "O Neo4j guarda os vetores.", nome="neo4j.md")])
    chat = ChatFalso(["O Neo4j guarda os vetores [1]."])
    r = AgenteChat(busca, chat, ConfigChat()).responder("  Qual banco guarda os vetores?  ")

    assert busca.perguntas == ["Qual banco guarda os vetores?"]
    msgs = chat.chamadas[0]["mensagens"]
    assert msgs[0]["content"] == SISTEMA
    assert "O Neo4j guarda os vetores." in msgs[-1]["content"]
    assert chat.chamadas[0]["num_ctx"] == 4096 and chat.chamadas[0]["temperatura"] == 0.2
    assert r.resposta == "O Neo4j guarda os vetores [1]."
    assert [t.fonte for t in r.contexto] == ["neo4j.md, trecho 1"]
    assert (r.n_recuperados, r.refeita_em_portugues, r.avisos) == (1, False, [])
    assert {"busca", "chat", "busca_rerank_rapido"} <= set(r.tempos_s)


def test_agente_corta_os_10_trechos_para_caber_no_contexto():
    chunks = [ranqueado(i, texto="palavra " * 500) for i in range(10)]
    chat = ChatFalso()
    cfg = ConfigChat()
    r = AgenteChat(BuscaFalsa(chunks), chat, cfg).responder("pergunta")
    assert r.n_recuperados == 10 and 1 <= len(r.contexto) < 10
    total_chars = sum(len(m["content"]) for m in chat.chamadas[0]["mensagens"])
    assert total_chars / cfg.chars_por_token + cfg.max_tokens_resposta < cfg.num_ctx


def test_agente_refaz_quando_resposta_vem_em_espanhol():
    chat = ChatFalso(["Hola, ¿en qué puedo ayudarte hoy?", "Olá, em que posso ajudar?"])
    r = AgenteChat(BuscaFalsa(), chat).responder("Oi!")
    assert r.resposta == "Olá, em que posso ajudar?" and r.refeita_em_portugues
    assert len(chat.chamadas) == 2
    assert chat.chamadas[1]["temperatura"] == 0.0
    assert chat.chamadas[1]["mensagens"][-1]["content"].endswith(REFORCO)
    assert r.avisos == []


def test_agente_avisa_quando_continua_fora_do_portugues():
    chat = ChatFalso(["Hello, how can I help you?", "Hello again, I can help you."])
    r = AgenteChat(BuscaFalsa(), chat).responder("Oi!")
    assert len(chat.chamadas) == 2
    assert any("nao respondeu em portugues" in a for a in r.avisos)


def test_agente_responde_mesmo_se_a_busca_falhar():
    chat = ChatFalso()
    r = AgenteChat(BuscaFalsa(falhar=True), chat).responder("Qual banco?")
    assert r.contexto == [] and r.n_recuperados == 0
    assert SEM_TRECHOS in chat.chamadas[0]["mensagens"][-1]["content"]
    assert any("busca nos documentos falhou (RuntimeError)" in a for a in r.avisos)


def test_agente_repassa_avisos_da_busca():
    r = AgenteChat(BuscaFalsa(avisos=["Reranker rapido-0.6B fora do ar"]), ChatFalso()).responder(
        "p"
    )
    assert r.avisos == ["Reranker rapido-0.6B fora do ar"]


def test_agente_usa_historico_da_sessao():
    chat = ChatFalso(["Olá! Sou o assistente.", "Você perguntou quem eu sou."])
    agente = AgenteChat(BuscaFalsa(), chat)
    agente.responder("Quem é você?", sessao="s1")
    agente.responder("O que eu perguntei?", sessao="s1")
    agente.responder("Outra sessão", sessao="s2")
    segunda = chat.chamadas[1]["mensagens"]
    assert segunda[1] == {"role": "user", "content": "Quem é você?"}
    assert segunda[2] == {"role": "assistant", "content": "Olá! Sou o assistente."}
    assert len(chat.chamadas[2]["mensagens"]) == 2  # sessao nova: so sistema + pergunta


def test_agente_repassa_modelo_escolhido():
    chat = ChatFalso()
    r = AgenteChat(BuscaFalsa(), chat).responder("p", modelo="outro:7b")
    assert chat.chamadas[0]["modelo"] == "outro:7b" and r.modelo == "outro:7b"


def test_agente_propaga_falha_do_ollama():
    with pytest.raises(ErroChat):
        AgenteChat(BuscaFalsa(), ChatFalso(falhar=True)).responder("p")


def test_agente_rejeita_pergunta_vazia():
    with pytest.raises(ValueError):
        AgenteChat(BuscaFalsa(), ChatFalso()).responder("   ")


def test_agente_status_inclui_chat():
    assert AgenteChat(BuscaFalsa(), ChatFalso()).status_servicos() == {
        "embedding": True,
        "rerank_rapido": True,
        "chat": True,
    }
