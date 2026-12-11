"""Testes unitarios dos clientes HTTP do llama-server (tokenizador e embedding)."""

import json

import httpx
import pytest

from backend.ingestao.embeddings import ClienteEmbedding, ErroEmbedding
from backend.ingestao.tokenizador import ErroTokenizacao, TokenizadorLlama

URL = "http://llama.teste"


def cliente_falso(responder):
    """Cria um ``httpx.Client`` que responde com a funcao ``responder``.

    Parameters
    ----------
    responder : callable
        Recebe um ``httpx.Request`` e devolve um ``httpx.Response``.

    Returns
    -------
    httpx.Client
        Cliente que nao faz chamadas de rede.
    """
    return httpx.Client(transport=httpx.MockTransport(responder))


# ---------------------------------------------------------------- tokenizador


def test_tokenizador_converte_pieces_str_e_bytes():
    texto = "aé😀"

    def responder(req):
        corpo = json.loads(req.content)
        assert req.url.path == "/tokenize"
        assert corpo == {"content": texto, "add_special": False, "with_pieces": True}
        emoji = list("😀".encode())
        return httpx.Response(
            200,
            json={
                "tokens": [
                    {"id": 1, "piece": "a"},
                    {"id": 2, "piece": "é"},
                    {"id": 3, "piece": emoji[:2]},
                    {"id": 4, "piece": emoji[2:]},
                ]
            },
        )

    tok = TokenizadorLlama(URL, cliente=cliente_falso(responder))
    assert tok.comprimentos_em_bytes(texto) == [1, 2, 2, 2]
    assert tok.contar(texto) == 4


def test_tokenizador_texto_vazio_nao_chama_servidor():
    def responder(req):
        raise AssertionError("nao deveria chamar o servidor")

    assert TokenizadorLlama(URL, cliente=cliente_falso(responder)).comprimentos_em_bytes("") == []


def test_tokenizador_detecta_texto_alterado_pelo_servidor():
    def responder(req):
        return httpx.Response(200, json={"tokens": [{"id": 1, "piece": " abc"}]})

    with pytest.raises(ErroTokenizacao, match="alterou o texto"):
        TokenizadorLlama(URL, cliente=cliente_falso(responder)).comprimentos_em_bytes("abc")


def test_tokenizador_erro_http_vira_erro_tokenizacao():
    tok = TokenizadorLlama(URL, cliente=cliente_falso(lambda req: httpx.Response(500)))
    with pytest.raises(ErroTokenizacao, match="Falha ao tokenizar"):
        tok.comprimentos_em_bytes("abc")


def test_tokenizador_piece_ausente_gera_erro():
    tok = TokenizadorLlama(
        URL, cliente=cliente_falso(lambda req: httpx.Response(200, json={"tokens": [123]}))
    )
    with pytest.raises(ErroTokenizacao, match="piece"):
        tok.comprimentos_em_bytes("abc")


# ------------------------------------------------------------------ embedding


def servidor_embedding(dimensao, chamadas, embaralhar=False):
    """Cria um responder que imita ``/v1/embeddings``.

    Parameters
    ----------
    dimensao : int
        Dimensao dos vetores devolvidos.
    chamadas : list
        Recebe a lista ``input`` de cada requisicao, para inspecao no teste.
    embaralhar : bool, optional
        Se ``True``, devolve os itens em ordem inversa.

    Returns
    -------
    callable
        Funcao ``responder`` para :func:`cliente_falso`.
    """

    def responder(req):
        entradas = json.loads(req.content)["input"]
        chamadas.append(entradas)
        dados = [
            {"index": i, "embedding": [float(len(t))] * dimensao} for i, t in enumerate(entradas)
        ]
        return httpx.Response(200, json={"data": dados[::-1] if embaralhar else dados})

    return responder


def test_embedding_divide_em_lotes_e_mantem_a_ordem():
    chamadas = []
    cli = ClienteEmbedding(
        URL, 3, tamanho_lote=2, cliente=cliente_falso(servidor_embedding(3, chamadas))
    )
    vetores = cli.gerar(["a", "bb", "ccc", "dddd", "eeeee"])
    assert chamadas == [["a", "bb"], ["ccc", "dddd"], ["eeeee"]]
    assert [v[0] for v in vetores] == [1.0, 2.0, 3.0, 4.0, 5.0]


def test_embedding_reordena_resposta_pelo_index():
    cli = ClienteEmbedding(
        URL, 2, cliente=cliente_falso(servidor_embedding(2, [], embaralhar=True))
    )
    assert [v[0] for v in cli.gerar(["a", "bb", "ccc"])] == [1.0, 2.0, 3.0]


def test_embedding_rejeita_dimensao_errada():
    cli = ClienteEmbedding(URL, 4096, cliente=cliente_falso(servidor_embedding(1024, [])))
    with pytest.raises(ErroEmbedding, match="dimensao 1024"):
        cli.gerar(["a"])


def test_embedding_rejeita_quantidade_errada():
    resp = httpx.Response(200, json={"data": [{"index": 0, "embedding": [0.0]}]})
    cli = ClienteEmbedding(URL, 1, cliente=cliente_falso(lambda req: resp))
    with pytest.raises(ErroEmbedding, match="Esperava 2"):
        cli.gerar(["a", "b"])


def test_embedding_rejeita_texto_vazio():
    cli = ClienteEmbedding(URL, 1, cliente=cliente_falso(servidor_embedding(1, [])))
    with pytest.raises(ValueError, match="vazios"):
        cli.gerar(["ok", "   "])


def test_embedding_erro_http_vira_erro_embedding():
    cli = ClienteEmbedding(URL, 1, cliente=cliente_falso(lambda req: httpx.Response(503)))
    with pytest.raises(ErroEmbedding, match="Falha ao gerar"):
        cli.gerar(["a"])


def test_embedding_lista_vazia_nao_chama_servidor():
    chamadas = []
    cli = ClienteEmbedding(URL, 1, cliente=cliente_falso(servidor_embedding(1, chamadas)))
    assert cli.gerar([]) == []
    assert chamadas == []
