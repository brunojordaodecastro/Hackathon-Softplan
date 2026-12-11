"""Testes das rotas do pre-validador com repositorio e modelo falsos."""

import pytest
from fastapi.testclient import TestClient

from backend.api.app import create_app
from backend.sinter.assistente import AssistenteSinter
from backend.sinter.regras import ConjuntoRegras
from backend.sinter.servico import ServicoSinter
from testes.unit.sinter_falsos import ChatFalso, RepositorioMemoria, cadastro_sem_area, ler_amostra

ALVO = "01.02.0018.0545.001"


@pytest.fixture
def cliente():
    servico = ServicoSinter(RepositorioMemoria(), ConjuntoRegras.carregar())
    app = create_app(
        servico_sinter=servico, assistente_sinter=AssistenteSinter(servico, ChatFalso())
    )
    with TestClient(app) as c:
        yield c


def importar(cliente, referencia=True):
    arquivos = {
        "cadastro": ("copia.csv", cadastro_sem_area(ALVO), "text/csv"),
        "lotes": ("lotes.geojson", ler_amostra("lotes.geojson"), "application/geo+json"),
    }
    if referencia:
        arquivos["referencia"] = (
            "original.csv",
            ler_amostra("cadastro_imobiliario.csv"),
            "text/csv",
        )
    return cliente.post("/api/importacoes", files=arquivos)


def test_fluxo_completo_importar_explicar_corrigir(cliente):
    r = importar(cliente)
    assert r.status_code == 201
    importacao = r.json()["id"]

    dados = cliente.get(f"/api/importacoes/{importacao}/imoveis").json()
    alvo = next(i for i in dados["imoveis"] if i["identificador"] == ALVO)
    assert "PRED-001" in [p["id"] for p in alvo["pendencias"]]
    assert dados["mapa"]["type"] == "FeatureCollection" and dados["extensao"]

    r = cliente.post(
        "/api/assistente/explicar",
        json={"importacao_id": importacao, "inscricao": ALVO, "pendencia_id": "PRED-001"},
    )
    assert r.status_code == 200
    explicacao = r.json()
    assert explicacao["valor_sugerido"] == "426.64"
    assert explicacao["fonte"]["titulo"].startswith("Manual do Sinter")

    r = cliente.patch(
        f"/api/importacoes/{importacao}/imoveis/{ALVO}",
        json={"campo": "area_construida", "valor": "426.64", "fonte": explicacao["fonte_sugestao"]},
    )
    assert r.status_code == 200 and r.json()["resolvidas"] == ["PRED-001"]
    historico = r.json()["imovel"]["correcoes"]
    assert historico[0]["valor_anterior"] == "" and historico[0]["valor_novo"] == "426.64"
    assert historico[0]["fonte"] == "original.csv, linha 10"


def test_pergunta(cliente):
    importacao = importar(cliente, referencia=False).json()["id"]
    r = cliente.post(
        "/api/assistente/perguntar",
        json={"importacao_id": importacao, "inscricao": ALVO, "pergunta": "Precisa de CEP?"},
    )
    assert r.status_code == 200 and r.json()["answer"]


@pytest.mark.parametrize(
    ("arquivos", "codigo"),
    [
        ({"cadastro": ("c.txt", b"x", "text/plain"), "lotes": ("l.geojson", b"{}", "x")}, 422),
        (
            {"cadastro": ("c.csv", b"geolot\n1\n", "text/csv"), "lotes": ("l.geojson", b"{}", "x")},
            422,
        ),
        ({"cadastro": ("c.csv", b"x", "text/csv")}, 422),
    ],
)
def test_importacao_invalida(cliente, arquivos, codigo):
    assert cliente.post("/api/importacoes", files=arquivos).status_code == codigo


def test_erros_http(cliente):
    assert cliente.get("/api/importacoes/nao-existe/imoveis").status_code == 404
    importacao = importar(cliente).json()["id"]
    corpo = {"campo": "geolot", "valor": "1", "fonte": "x"}
    assert (
        cliente.patch(f"/api/importacoes/{importacao}/imoveis/{ALVO}", json=corpo).status_code
        == 422
    )
    corpo = {"campo": "area_construida", "valor": "1", "fonte": "x"}
    assert (
        cliente.patch(f"/api/importacoes/{importacao}/imoveis/zzz", json=corpo).status_code == 404
    )
    pedido = {"importacao_id": importacao, "inscricao": ALVO, "pendencia_id": "NAO-EXISTE"}
    assert cliente.post("/api/assistente/explicar", json=pedido).status_code == 404


def test_sem_modulo_sinter_responde_503():
    from testes.unit.test_api import AgenteFalso, OllamaFalso

    with TestClient(create_app(agente=AgenteFalso(), ollama=OllamaFalso())) as c:
        assert c.get("/api/importacoes/x/imoveis").status_code == 503


def test_status_do_assistente(cliente):
    assert cliente.get("/api/assistente/status").json() == {"online": True}
