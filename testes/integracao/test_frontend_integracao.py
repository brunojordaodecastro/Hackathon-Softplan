"""Integracao frontend <-> backend: Vite (proxy /api) -> uvicorn -> Neo4j/llama.cpp/Ollama.

Sobe a API real com ``uvicorn`` e o servidor de desenvolvimento do Vite em
portas livres, e faz pelo proxy do Vite as mesmas chamadas que o
``frontend/src/api.js`` faz: listar, enviar e remover documentos e
conversar no chat. Tambem confere que o frontend compila e passa no lint.
"""

import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

from backend.chatbot.idioma import parece_portugues
from testes.arquivos_teste import docx_minimo

RAIZ = Path(__file__).resolve().parents[2]
FRONTEND = RAIZ / "frontend"
VITE = FRONTEND / "node_modules" / "vite" / "bin" / "vite.js"
OXLINT = FRONTEND / "node_modules" / ".bin" / ("oxlint.cmd" if os.name == "nt" else "oxlint")
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(
    NODE is None or not VITE.exists(), reason="Node ou frontend/node_modules ausente"
)


def porta_livre():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def esperar(url, timeout_s, processo, log):
    fim = time.monotonic() + timeout_s
    while time.monotonic() < fim:
        if processo.poll() is not None:
            saida = log.read_text(errors="replace")[-2000:]
            pytest.fail(f"Processo terminou antes de responder em {url}:\n{saida}")
        try:
            if httpx.get(url, timeout=3).status_code < 500:
                return
        except httpx.HTTPError:
            pass
        time.sleep(1)
    pytest.fail(
        f"Sem resposta em {url} apos {timeout_s}s:\n{log.read_text(errors='replace')[-2000:]}"
    )


def iniciar(comando, cwd, env, log):
    arquivo = open(log, "w", encoding="utf-8")  # noqa: SIM115 - fica aberto enquanto o processo roda
    return subprocess.Popen(comando, cwd=cwd, env=env, stdout=arquivo, stderr=subprocess.STDOUT)


@pytest.fixture(scope="module")
def vite(tmp_path_factory, driver, llama_embedding, reranker_rapido, ollama):
    """URL do Vite com o proxy apontando para uma API real em porta livre."""
    pasta = tmp_path_factory.mktemp("frontend")
    uploads = pasta / "uploads"
    porta_api, porta_vite = porta_livre(), porta_livre()
    env = {
        **os.environ,
        "DOCUMENTOS_DIR": str(uploads),
        "DOCUMENTOS_MAX": "50",
        "PYTHONIOENCODING": "utf-8",
        "API_URL": f"http://127.0.0.1:{porta_api}",
    }

    api = iniciar(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "backend.api.app:create_app",
            "--factory",
            "--host",
            "127.0.0.1",
            "--port",
            str(porta_api),
        ],
        RAIZ,
        env,
        pasta / "api.log",
    )
    vite_proc = iniciar(
        # --bypass-lock: o Vite 8 recusa um segundo servidor do mesmo projeto, e o
        # desenvolvedor pode estar com o "npm run dev" aberto enquanto roda os testes.
        [
            NODE,
            str(VITE),
            "--host",
            "127.0.0.1",
            "--port",
            str(porta_vite),
            "--strictPort",
            "--bypass-lock",
        ],
        FRONTEND,
        env,
        pasta / "vite.log",
    )
    try:
        esperar(f"http://127.0.0.1:{porta_api}/api/health", 120, api, pasta / "api.log")
        esperar(f"http://127.0.0.1:{porta_vite}/", 60, vite_proc, pasta / "vite.log")
        yield f"http://127.0.0.1:{porta_vite}", uploads
    finally:
        for processo in (vite_proc, api):
            processo.terminate()
            try:
                processo.wait(timeout=15)
            except subprocess.TimeoutExpired:
                processo.kill()


def test_vite_serve_a_aplicacao(vite):
    base, _ = vite
    html = httpx.get(f"{base}/").text
    assert '<div id="root">' in html


def test_proxy_health_e_modelos(vite):
    base, _ = vite
    saude = httpx.get(f"{base}/api/health", timeout=30).json()
    modelos = httpx.get(f"{base}/api/models", timeout=30).json()

    assert saude["ok"], saude
    assert set(saude["servicos"]) == {"embedding", "rerank_rapido", "chat", "neo4j"}
    assert modelos and "name" in modelos[0]


def test_fluxo_completo_documentos_e_chat_pelo_proxy(vite):
    base, uploads = vite
    cliente = httpx.Client(base_url=base, timeout=600)
    arquivo = docx_minimo(["O código da sala secreta do projeto Vega é 7319."])

    enviado = cliente.post("/api/documents", files={"file": ("vega.docx", arquivo)})
    assert enviado.status_code == 201, enviado.text
    doc = enviado.json()
    try:
        assert doc["name"] == "vega.docx" and doc["chunks"] >= 1
        assert doc["id"] in {d["id"] for d in cliente.get("/api/documents").json()}
        assert (uploads / "vega.docx").exists()

        chat = cliente.post(
            "/api/chat",
            json={
                "model": "ollmoe",
                "message": "Qual é o código da sala secreta do projeto Vega?",
                "session_id": "teste-frontend",
            },
        )
        assert chat.status_code == 200, chat.text
        corpo = chat.json()
        assert "7319" in corpo["answer"], corpo["answer"]
        assert parece_portugues(corpo["answer"]), corpo["answer"]
        assert corpo["context"][0]["source"].startswith("vega.docx")
        assert {"source", "text"} <= set(corpo["context"][0])
    finally:
        removido = cliente.delete(f"/api/documents/{doc['id']}")
    assert removido.status_code == 204
    assert doc["id"] not in {d["id"] for d in cliente.get("/api/documents").json()}
    assert not (uploads / "vega.docx").exists()


def test_erro_da_api_chega_ao_frontend_com_detail(vite):
    base, _ = vite
    r = httpx.post(f"{base}/api/documents", files={"file": ("planilha.xlsx", b"x")}, timeout=30)
    assert r.status_code == 422
    assert "nao permitido" in r.json()["detail"]  # o api.js mostra este texto ao usuario


def test_frontend_compila(tmp_path):
    saida = subprocess.run(
        [NODE, str(VITE), "build", "--outDir", str(tmp_path / "dist"), "--emptyOutDir"],
        cwd=FRONTEND,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
    )
    assert saida.returncode == 0, saida.stdout[-2000:] + saida.stderr[-2000:]
    assert (tmp_path / "dist" / "index.html").exists()


@pytest.mark.skipif(not OXLINT.exists(), reason="oxlint nao instalado")
def test_frontend_passa_no_lint():
    saida = subprocess.run(
        [str(OXLINT), "src"],
        cwd=FRONTEND,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )
    assert saida.returncode == 0, saida.stdout[-2000:] + saida.stderr[-2000:]
