"""Testes das rotas HTTP do pre-validador com um Ollama falso."""

import json
import zipfile
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.app import app
from backend.sinter.api import obter_assistente, obter_repositorio
from backend.sinter.assistente import ClienteOllama, ConfigAssistente, remover_valores_sem_fonte
from backend.sinter.importacoes import RepositorioImportacoes

TESTE = Path(__file__).resolve().parent.parent / "dados" / "Base_piloto_Sinter_SC_Falhas.zip"


class OllamaFalso:
    """Imita a API do Ollama e guarda o que recebeu."""

    def __init__(self, conteudo=None, falhar=False):
        self.pedidos = []
        self.conteudo = conteudo or json.dumps(
            {
                "explicacao": "O CEP é obrigatório e está vazio. O CEP correto é 89999-999.",
                "acoes": ["Conferir o CEP no cadastro municipal."],
            }
        )
        self.falhar = falhar

    def __call__(self, request):
        if self.falhar:
            raise httpx.ConnectError("recusado", request=request)
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "modelo-teste"}]})
        self.pedidos.append(json.loads(request.content))
        return httpx.Response(
            200, json={"message": {"role": "assistant", "content": self.conteudo}}
        )


@pytest.fixture
def cliente():
    ollama = OllamaFalso()
    config = ConfigAssistente(url="http://ollama.teste", modelo="modelo-teste")
    repositorio = RepositorioImportacoes()
    app.dependency_overrides[obter_repositorio] = lambda: repositorio
    app.dependency_overrides[obter_assistente] = lambda: ClienteOllama(
        config, httpx.MockTransport(ollama)
    )
    with TestClient(app) as http:
        yield http, ollama
    app.dependency_overrides.clear()


def importar(http):
    with zipfile.ZipFile(TESTE) as z:
        arquivos = {
            "imoveis": ("imoveis.csv", z.read("imoveis.csv"), "text/csv"),
            "lotes": ("lotes.geojson", z.read("lotes.geojson"), "application/geo+json"),
        }
    resposta = http.post("/api/importacoes", files=arquivos)
    assert resposta.status_code == 201, resposta.text
    return resposta.json()


def test_fluxo_importar_listar_corrigir(cliente):
    http, _ = cliente
    importacao = importar(http)
    assert importacao["resumo"]["poligonos"] == 39
    assert len(importacao["lotes"]["features"]) == 39

    lista = http.get(f"/api/importacoes/{importacao['id']}/imoveis").json()
    imovel = next(i for i in lista["imoveis"] if i["chave"] == "01.13.0013.1803")
    (pendencia,) = imovel["pendencias"]
    assert (pendencia["rotulo"], pendencia["valor_atual"]) == ("CEP", None)
    assert pendencia["correcao"]["rotulo"] == "CEP conferido"

    resposta = http.patch(
        f"/api/importacoes/{importacao['id']}/imoveis/01.13.0013.1803",
        json={"campo": "cep", "valor": "89289613"},
    )
    assert resposta.status_code == 200
    corpo = resposta.json()
    assert corpo["imovel"]["status"] == "ok"
    assert corpo["alteracao"]["antes"] is None
    assert corpo["resumo"]["pendencias_cadastrais"] == 4


def test_erros_de_correcao(cliente):
    http, _ = cliente
    importacao = importar(http)
    url = f"/api/importacoes/{importacao['id']}/imoveis"
    assert http.patch(f"{url}/nao-existe", json={"campo": "cep", "valor": "1"}).status_code == 404
    assert (
        http.patch(f"{url}/01.13.0013.1803", json={"campo": "geolot", "valor": "1"}).status_code
        == 422
    )
    assert http.get("/api/importacoes/nao-existe/imoveis").status_code == 404


def test_importacao_com_gabarito_e_recusada(cliente):
    http, _ = cliente
    with zipfile.ZipFile(TESTE) as z:
        arquivos = {
            "imoveis": ("gabarito.csv", z.read("gabarito.csv"), "text/csv"),
            "lotes": ("lotes.geojson", z.read("lotes.geojson"), "application/geo+json"),
        }
    resposta = http.post("/api/importacoes", files=arquivos)
    assert resposta.status_code == 422
    assert "gabarito" in resposta.json()["detail"]


def test_explicacao_envia_so_o_necessario_e_descarta_valor_inventado(cliente):
    http, ollama = cliente
    importacao = importar(http)
    resposta = http.post(
        "/api/assistente/explicar",
        json={
            "importacao_id": importacao["id"],
            "chave": "01.13.0013.1803",
            "codigo": "CEP_AUSENTE",
        },
    )
    assert resposta.status_code == 200, resposta.text
    corpo = resposta.json()
    assert corpo["explicacao"] == "O CEP é obrigatório e está vazio."
    assert corpo["fonte"].startswith("Modelo de dados do Sinter")
    enviado = ollama.pedidos[0]["messages"][1]["content"]
    assert "AFONSO SPITZNER" in enviado
    assert "codigo_cadastro" not in enviado
    assert "36875" not in enviado  # area do terreno nao e necessaria para o CEP


def test_pendencia_ja_resolvida_nao_e_explicada(cliente):
    http, _ = cliente
    importacao = importar(http)
    http.patch(
        f"/api/importacoes/{importacao['id']}/imoveis/01.13.0013.1803",
        json={"campo": "cep", "valor": "89289613"},
    )
    resposta = http.post(
        "/api/assistente/explicar",
        json={
            "importacao_id": importacao["id"],
            "chave": "01.13.0013.1803",
            "codigo": "CEP_AUSENTE",
        },
    )
    assert resposta.status_code == 409


def test_ollama_fora_do_ar_nao_impede_a_revisao(cliente):
    http, _ = cliente
    config = ConfigAssistente(url="http://ollama.teste", modelo="modelo-teste")
    app.dependency_overrides[obter_assistente] = lambda: ClienteOllama(
        config, httpx.MockTransport(OllamaFalso(falhar=True))
    )
    importacao = importar(http)
    assert http.get("/api/assistente/status").json()["disponivel"] is False
    resposta = http.post(
        "/api/assistente/explicar",
        json={
            "importacao_id": importacao["id"],
            "chave": "01.13.0013.1803",
            "codigo": "CEP_AUSENTE",
        },
    )
    assert resposta.status_code == 503
    correcao = http.patch(
        f"/api/importacoes/{importacao['id']}/imoveis/01.13.0013.1803",
        json={"campo": "cep", "valor": "89289613"},
    )
    assert correcao.json()["imovel"]["status"] == "ok"


def test_status_e_pergunta(cliente):
    http, ollama = cliente
    ollama.conteudo = "O imóvel é territorial e está sem CEP."
    importacao = importar(http)
    assert http.get("/api/assistente/status").json() == {
        "disponivel": True,
        "modelo": "modelo-teste",
        "detalhe": "Ollama local",
    }
    resposta = http.post(
        "/api/assistente/perguntar",
        json={
            "importacao_id": importacao["id"],
            "chave": "01.13.0013.1803",
            "pergunta": "Qual o tipo?",
        },
    )
    assert resposta.json()["resposta"] == "O imóvel é territorial e está sem CEP."


def test_filtro_de_valores_sem_fonte():
    fonte = '{"cep": "12345", "inscricao": "01.13.0013.1803"}'
    texto = "O CEP 12345 tem cinco dígitos. Use 89289-613. A inscrição 01.13.0013.1803 está certa."
    assert remover_valores_sem_fonte(texto, fonte) == (
        "O CEP 12345 tem cinco dígitos. A inscrição 01.13.0013.1803 está certa."
    )
