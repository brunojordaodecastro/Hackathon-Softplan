"""Testes unitarios da busca: RRF, escape Lucene, cliente de rerank e cascata."""

import json

import httpx
import pytest

from backend.busca.config import ConfigBusca, ler_booleano
from backend.busca.fusao import fundir_rrf
from backend.busca.rerank import ClienteRerank, ErroRerank
from backend.busca.servico import ServicoBusca
from dados.busca import BuscadorChunks, escapar_lucene
from dados.modelos import ChunkEncontrado

# ------------------------------------------------------------------------ RRF


def test_rrf_soma_posicoes_e_favorece_quem_aparece_nas_duas_listas():
    r = dict(fundir_rrf([["a", "b", "c"], ["c", "d"]], k=60))
    assert r["c"] == pytest.approx(1 / 63 + 1 / 61)
    assert r["a"] == pytest.approx(1 / 61)
    assert max(r, key=r.get) == "c"


def test_rrf_ordena_decrescente_e_ignora_repeticao_na_mesma_lista():
    r = fundir_rrf([["a", "a", "b"]], k=1)
    assert r == [("a", 0.5), ("b", pytest.approx(1 / 3))]


def test_rrf_listas_vazias():
    assert fundir_rrf([[], []]) == []


def test_rrf_k_invalido():
    with pytest.raises(ValueError):
        fundir_rrf([["a"]], k=0)


# --------------------------------------------------------------- escape Lucene


@pytest.mark.parametrize(
    "entrada, esperado",
    [
        ("Qual é o banco?", r"qual é o banco\?"),
        ('"frase" AND (x OR y)', r"\"frase\" and \(x or y\)"),
        ("a:b/c-d+e", r"a\:b\/c\-d\+e"),
        ("  muitos   espaços \n", "muitos espaços"),
        ("   ", ""),
    ],
)
def test_escapar_lucene(entrada, esperado):
    assert escapar_lucene(entrada) == esperado


def test_busca_textual_vazia_nao_consulta_o_banco():
    assert BuscadorChunks(driver=None).buscar_textual("   ", 10) == []


@pytest.mark.parametrize("k", [0, -5])
def test_busca_rejeita_k_invalido(k):
    with pytest.raises(ValueError):
        BuscadorChunks(driver=None).buscar_vetorial([0.1], k)
    with pytest.raises(ValueError):
        BuscadorChunks(driver=None).buscar_textual("x", k)


# ------------------------------------------------------------- cliente rerank


def cliente(responder):
    return httpx.Client(transport=httpx.MockTransport(responder))


def test_rerank_envia_query_e_ordena_por_nota():
    def responder(req):
        corpo = json.loads(req.content)
        assert req.url.path == "/v1/rerank"
        assert corpo == {"query": "pergunta", "documents": ["a", "b", "c"], "top_n": 2}
        return httpx.Response(
            200,
            json={
                "results": [
                    {"index": 0, "relevance_score": 0.1},
                    {"index": 2, "relevance_score": 0.9},
                ]
            },
        )

    r = ClienteRerank("http://x", "t", cliente=cliente(responder)).reranquear(
        "pergunta", ["a", "b", "c"], 2
    )
    assert r == [(2, 0.9), (0, 0.1)]


def test_rerank_top_n_maior_que_documentos_e_limitado():
    def responder(req):
        assert json.loads(req.content)["top_n"] == 1
        return httpx.Response(200, json={"results": [{"index": 0, "relevance_score": 0.5}]})

    assert ClienteRerank("http://x", "t", cliente=cliente(responder)).reranquear(
        "p", ["a"], 50
    ) == [(0, 0.5)]


def test_rerank_sem_documentos_nao_chama_servidor():
    def responder(req):
        raise AssertionError("nao deveria chamar")

    assert ClienteRerank("http://x", "t", cliente=cliente(responder)).reranquear("p", []) == []


@pytest.mark.parametrize(
    "resultados",
    [
        [{"index": 5, "relevance_score": 0.5}],
        [{"index": 0, "relevance_score": 0.5}, {"index": 0, "relevance_score": 0.4}],
    ],
)
def test_rerank_rejeita_indices_invalidos(resultados):
    resp = httpx.Response(200, json={"results": resultados})
    with pytest.raises(ErroRerank, match="indices invalidos"):
        ClienteRerank("http://x", "t", cliente=cliente(lambda req: resp)).reranquear(
            "p", ["a", "b"]
        )


def test_rerank_erro_http():
    with pytest.raises(ErroRerank, match="Falha no reranker"):
        ClienteRerank("http://x", "t", cliente=cliente(lambda req: httpx.Response(500))).reranquear(
            "p", ["a"]
        )


def test_rerank_online_trata_503_e_conexao_recusada():
    assert ClienteRerank("http://x", "t", cliente=cliente(lambda req: httpx.Response(200))).online()
    assert not ClienteRerank(
        "http://x", "t", cliente=cliente(lambda req: httpx.Response(503))
    ).online()

    def recusar(req):
        raise httpx.ConnectError("recusado")

    assert not ClienteRerank("http://x", "t", cliente=cliente(recusar)).online()


# ------------------------------------------------------------------- config


def test_config_exige_cascata_decrescente():
    with pytest.raises(ValueError, match="top_final <= top_rapido <= candidatos"):
        ConfigBusca(candidatos=10, top_rapido=20, top_final=5)
    with pytest.raises(ValueError, match="candidatos"):
        ConfigBusca(candidatos=0)


def test_config_padrao_e_100_20_10():
    c = ConfigBusca()
    assert (c.candidatos, c.top_rapido, c.top_final) == (100, 20, 10)


# ------------------------------------------------------------- servico (cascata)


def chunk(i, score=0.0):
    return ChunkEncontrado(f"d:{i}", "d", "doc.md", i, f"texto {i}", 10, score)


class BuscadorFalso:
    def __init__(self, vetoriais, textuais, total=None):
        self.vetoriais, self.textuais = vetoriais, textuais
        self.total = len({c.id for c in vetoriais + textuais}) if total is None else total
        self.k_pedido = {}
        self.consultas_textuais = []

    def total_chunks(self):
        return self.total

    def buscar_vetorial(self, vetor, k):
        self.k_pedido["vetorial"] = k
        return self.vetoriais[:k]

    def buscar_textual(self, consulta, k):
        self.k_pedido["textual"] = k
        self.consultas_textuais.append(consulta)
        return self.textuais[:k]


class EmbeddingFalso:
    def __init__(self, online=True):
        self._online = online
        self.textos = []

    def online(self):
        return self._online

    def gerar(self, textos):
        self.textos.extend(textos)
        return [[0.0] for _ in textos]


class RerankFalso:
    """Nota = numero do chunk no texto (o maior vence); registra o que recebeu."""

    def __init__(self, nome, online=True, falhar=False):
        self.nome, self._online, self.falhar = nome, online, falhar
        self.recebidos = []

    def online(self):
        return self._online

    def reranquear(self, pergunta, documentos, top_n=None):
        if self.falhar:
            raise RuntimeError("timeout")
        self.recebidos.append(list(documentos))
        pares = sorted(
            ((i, float(d.split()[-1])) for i, d in enumerate(documentos)),
            key=lambda p: p[1],
            reverse=True,
        )
        return pares[:top_n]


def montar(
    vetoriais,
    textuais,
    emb=None,
    rapido=None,
    denso=None,
    total=None,
    config=None,
):
    config = config or ConfigBusca(candidatos=100, top_rapido=20, top_final=10)
    emb = emb or EmbeddingFalso()
    rapido = rapido or RerankFalso("rapido")
    denso = denso or RerankFalso("denso")
    buscador = BuscadorFalso(vetoriais, textuais, total)
    return ServicoBusca(buscador, emb, rapido, denso, config), buscador, emb, rapido, denso


def test_cascata_100_20_10():
    vet = [chunk(i, 1 - i / 200) for i in range(100)]
    txt = [chunk(i, 10.0) for i in range(50, 150)]
    servico, buscador, emb, rapido, denso = montar(vet, txt)

    r = servico.buscar("pergunta")

    assert buscador.k_pedido == {"vetorial": 100, "textual": 100}
    assert r.n_candidatos == 100
    assert len(rapido.recebidos[0]) == 100
    assert len(denso.recebidos[0]) == 20
    assert len(r.chunks) == 10
    assert [c.posicao for c in r.chunks] == list(range(1, 11))
    notas = [c.score_rerank_denso for c in r.chunks]
    assert notas == sorted(notas, reverse=True)
    assert r.etapas == ["vetorial", "bm25", "rrf", "rerank_rapido", "rerank_denso"]
    assert r.completa and r.avisos == []
    assert all(c.score_rerank_rapido is not None for c in r.chunks)


def test_pergunta_recebe_instrucao_so_no_embedding():
    servico, buscador, emb, _, _ = montar([chunk(1)], [chunk(1)])
    servico.buscar("Qual banco?")
    assert emb.textos[0].startswith("Instruct: ") and emb.textos[0].endswith("\nQuery:Qual banco?")
    assert buscador.consultas_textuais == ["Qual banco?"]


def test_scores_de_origem_sao_preservados():
    servico, *_ = montar([chunk(1, 0.9)], [chunk(1, 7.5), chunk(2, 3.0)])
    r = servico.buscar("p")
    por_id = {c.id: c for c in r.chunks}
    assert (por_id["d:1"].score_vetorial, por_id["d:1"].score_bm25) == (0.9, 7.5)
    assert (por_id["d:2"].score_vetorial, por_id["d:2"].score_bm25) == (None, 3.0)


def test_banco_vazio_nao_chama_modelos():
    rapido = RerankFalso("rapido")
    servico, _, emb, _, _ = montar([], [], rapido=rapido, total=0)
    r = servico.buscar("p")
    assert r.chunks == [] and "nao tem chunks" in r.avisos[0]
    assert emb.textos == [] and rapido.recebidos == []


def test_menos_chunks_que_o_limite():
    servico, *_ = montar([chunk(i) for i in range(3)], [])
    r = servico.buscar("p")
    assert r.n_candidatos == 3 and [c.indice for c in r.chunks] == [2, 1, 0]


def test_embedding_fora_do_ar_usa_so_bm25():
    servico, buscador, *_ = montar(
        [chunk(1)], [chunk(2), chunk(3)], emb=EmbeddingFalso(online=False)
    )
    r = servico.buscar("p")
    assert "vetorial" not in buscador.k_pedido
    assert "vetorial" not in r.etapas and "embedding fora do ar" in r.avisos[0]
    assert {c.id for c in r.chunks} == {"d:2", "d:3"}
    assert not r.completa


def test_rapido_fora_do_ar_denso_recebe_top_rapido_do_rrf():
    vet = [chunk(i) for i in range(50)]
    servico, _, _, rapido, denso = montar(vet, [], rapido=RerankFalso("rapido", online=False))
    r = servico.buscar("p")
    assert rapido.recebidos == []
    assert len(denso.recebidos[0]) == 20
    assert denso.recebidos[0][0] == "texto 0"  # primeiro do RRF
    assert len(r.chunks) == 10 and r.chunks[0].score_rerank_rapido is None
    assert any("rapido fora do ar" in a for a in r.avisos)


def test_denso_falha_mantem_ordem_do_rapido():
    vet = [chunk(i) for i in range(50)]
    servico, *_ = montar(vet, [], denso=RerankFalso("denso", falhar=True))
    r = servico.buscar("p")
    assert [c.indice for c in r.chunks] == list(range(49, 39, -1))
    assert all(c.score_rerank_denso is None for c in r.chunks)
    assert "rerank_denso" not in r.etapas
    assert any("denso falhou (RuntimeError)" in a for a in r.avisos)


def test_dois_rerankers_fora_usa_ordem_do_rrf():
    vet = [chunk(i) for i in range(30)]
    servico, *_ = montar(
        vet,
        [],
        rapido=RerankFalso("rapido", online=False),
        denso=RerankFalso("denso", online=False),
    )
    r = servico.buscar("p")
    assert [c.indice for c in r.chunks] == list(range(10))
    assert len(r.avisos) == 2


def test_pergunta_vazia():
    servico, *_ = montar([], [])
    with pytest.raises(ValueError):
        servico.buscar("  ")


# ------------------------------------------------------- modo demo (so 0.6B)


def test_modo_demo_rapido_recebe_100_e_entrega_10_sem_chamar_o_denso():
    vet = [chunk(i) for i in range(100)]
    txt = [chunk(i) for i in range(50, 150)]
    servico, _, _, rapido, denso = montar(vet, txt, config=ConfigBusca(usar_rerank_denso=False))

    r = servico.buscar("pergunta")

    assert r.n_candidatos == 100
    assert len(rapido.recebidos) == 1 and len(rapido.recebidos[0]) == 100
    assert denso.recebidos == []
    assert len(r.chunks) == 10
    notas = [c.score_rerank_rapido for c in r.chunks]
    assert notas == sorted(notas, reverse=True) and None not in notas
    assert all(c.score_rerank_denso is None for c in r.chunks)
    assert r.etapas == ["vetorial", "bm25", "rrf", "rerank_rapido"]
    assert "rerank_denso" not in r.tempos_s
    assert r.completa and not r.rerank_denso_ativo


def test_modo_demo_nao_consulta_saude_do_denso():
    denso = RerankFalso("denso", online=False)
    servico, *_ = montar([chunk(1)], [], denso=denso, config=ConfigBusca(usar_rerank_denso=False))
    assert servico.status_servicos() == {"embedding": True, "rerank_rapido": True}
    r = servico.buscar("p")
    assert r.avisos == [] and r.completa


def test_modo_demo_com_rapido_fora_usa_ordem_do_rrf():
    vet = [chunk(i) for i in range(30)]
    servico, *_ = montar(
        vet,
        [],
        rapido=RerankFalso("rapido", online=False),
        config=ConfigBusca(usar_rerank_denso=False),
    )
    r = servico.buscar("p")
    assert [c.indice for c in r.chunks] == list(range(10))
    assert not r.completa and any("rapido fora do ar" in a for a in r.avisos)


def test_modo_completo_continua_exigindo_o_denso():
    servico, *_ = montar([chunk(1)], [], denso=RerankFalso("denso", online=False))
    r = servico.buscar("p")
    assert r.rerank_denso_ativo and not r.completa


@pytest.mark.parametrize(
    "valor, esperado",
    [
        ("true", True),
        ("SIM", True),
        ("1", True),
        ("false", False),
        ("nao", False),
        ("0", False),
        (None, True),
        ("", True),
    ],
)
def test_ler_booleano(valor, esperado):
    assert ler_booleano(valor, padrao=True) is esperado


def test_ler_booleano_invalido():
    with pytest.raises(ValueError, match="booleano"):
        ler_booleano("talvez", padrao=True)


def test_config_le_busca_usar_denso(monkeypatch, tmp_path):
    monkeypatch.setenv("BUSCA_USAR_DENSO", "false")
    assert ConfigBusca.do_ambiente(tmp_path / "inexistente.env").usar_rerank_denso is False
    monkeypatch.setenv("BUSCA_USAR_DENSO", "true")
    assert ConfigBusca.do_ambiente(tmp_path / "inexistente.env").usar_rerank_denso is True
