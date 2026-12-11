"""Testes do instalador (dependencias/install.ps1, start.ps1 e os .bat).

Os testes offline rodam sempre. Os marcados com `instalacao` usam a internet.
O instalador e copiado para uma pasta temporaria, entao o projeto real nunca e alterado.
"""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]
DEP = RAIZ / "dependencias"
POWERSHELL = shutil.which("powershell") or shutil.which("pwsh")

pytestmark = pytest.mark.skipif(POWERSHELL is None, reason="PowerShell indisponivel")


def ps(args, cwd=None, timeout=120):
    return subprocess.run(
        [POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        cwd=cwd,
        timeout=timeout,
    )


@pytest.fixture
def copia(tmp_path):
    """Copia isolada do instalador: <tmp>/dependencias e <tmp>/.env."""
    destino = tmp_path / "dependencias"
    shutil.copytree(DEP, destino, ignore=shutil.ignore_patterns("llama.cpp", "neo4j", "models"))
    (tmp_path / ".env").write_text("NEO4J_PASSWORD=teste12345\n", encoding="utf-8")
    return destino


def modelos():
    return json.loads((DEP / "models.json").read_text(encoding="utf-8"))["models"]


# ---------- estrutura ----------


@pytest.mark.parametrize(
    "arquivo",
    [
        "dependencias/install.ps1",
        "dependencias/start.ps1",
        "dependencias/models.json",
        "dependencias/requirements.txt",
        "instalar.bat",
        "iniciar.bat",
    ],
)
def test_arquivos_existem(arquivo):
    assert (RAIZ / arquivo).is_file()


@pytest.mark.parametrize("script", ["install.ps1", "start.ps1"])
def test_sintaxe_powershell(script):
    cmd = (
        "$e=$null; [void][System.Management.Automation.Language.Parser]"
        f"::ParseFile('{DEP / script}',[ref]$null,[ref]$e); "
        "if($e){$e|%{$_.Message}; exit 1}"
    )
    r = ps(["-Command", cmd])
    assert r.returncode == 0, r.stdout + r.stderr


@pytest.mark.parametrize(
    "bat,alvo", [("instalar.bat", "install.ps1"), ("iniciar.bat", "start.ps1")]
)
def test_bat_chama_script_existente(bat, alvo):
    texto = (RAIZ / bat).read_text(encoding="utf-8")
    assert "-ExecutionPolicy Bypass" in texto
    assert f"dependencias\\{alvo}" in texto


def test_gitignore_ignora_artefatos():
    linhas = (RAIZ / ".gitignore").read_text(encoding="utf-8").splitlines()
    for item in ("dependencias/llama.cpp/", "dependencias/neo4j/", "dependencias/models/"):
        assert item in linhas


# ---------- conteudo das listas ----------


def test_models_json_valido():
    lista = modelos()
    assert lista, "nenhum modelo configurado"
    for m in lista:
        assert m["repo"].count("/") == 1
        assert m["arquivo"].endswith(".gguf")


def test_requirements_cobrem_imports_do_codigo():
    pacote_por_modulo = {"dotenv": "python-dotenv"}
    stdlib = __import__("sys").stdlib_module_names
    internos = {p.name for p in RAIZ.iterdir() if p.is_dir()} | {
        p.stem for d in (RAIZ / "backend", RAIZ / "testes") for p in d.rglob("*.py")
    }
    usados = set()
    for pasta in ("backend", "testes"):
        for arq in (RAIZ / pasta).rglob("*.py"):
            for m in re.finditer(
                r"^\s*(?:import|from)\s+(\w+)", arq.read_text(encoding="utf-8"), re.M
            ):
                nome = m.group(1)
                if nome not in stdlib and nome not in internos and nome != "__future__":
                    usados.add(pacote_por_modulo.get(nome, nome))
    declarados = {
        linha.split("==")[0].split(">=")[0].strip().lower()
        for linha in (DEP / "requirements.txt").read_text().splitlines()
        if linha.strip()
    }
    faltando = {u for u in usados if u.lower() not in declarados}
    assert not faltando, f"faltam no requirements.txt: {faltando}"


def test_env_aponta_para_porta_do_start():
    env = (RAIZ / ".env").read_text(encoding="utf-8") if (RAIZ / ".env").exists() else ""
    m = re.search(r"EMBEDDING_URL=.*:(\d+)", env)
    if not m:
        pytest.skip("EMBEDDING_URL ausente no .env")
    assert f"--port {m.group(1)}" in (DEP / "start.ps1").read_text(encoding="utf-8")


# ---------- verificacao: o que ja existe nao e baixado de novo ----------


def test_pula_modelos_ja_baixados(copia):
    pasta = copia / "models"
    pasta.mkdir()
    for m in modelos():
        (pasta / m["arquivo"]).write_bytes(b"x")
    r = ps(["-File", str(copia / "install.ps1"), "-Only", "models"])
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.count("ok:") == len(modelos())
    assert "baixando" not in r.stdout
    assert "Concluido" in r.stdout


def test_pula_llama_ja_instalado(copia):
    (copia / "llama.cpp").mkdir()
    (copia / "llama.cpp" / "llama-server.exe").write_bytes(b"x")
    r = ps(["-File", str(copia / "install.ps1"), "-Only", "llama"])
    assert r.returncode == 0, r.stdout + r.stderr
    assert (copia / "llama.cpp" / "llama-server.exe").read_bytes() == b"x"


def test_pula_neo4j_ja_instalado(copia):
    (copia / "neo4j").mkdir()
    r = ps(["-File", str(copia / "install.ps1"), "-Only", "neo4j"])
    assert r.returncode == 0, r.stdout + r.stderr
    assert "Instalando Java" not in r.stdout


def test_only_aceita_lista_com_virgula(copia):
    (copia / "llama.cpp").mkdir()
    (copia / "llama.cpp" / "llama-server.exe").write_bytes(b"x")
    (copia / "neo4j").mkdir()
    r = ps(["-File", str(copia / "install.ps1"), "-Only", "llama,neo4j"])
    assert r.returncode == 0, r.stdout + r.stderr
    assert "== llama.cpp" in r.stdout and "== neo4j" in r.stdout
    assert "== modelos" not in r.stdout and "== venv" not in r.stdout


def test_falha_com_erro_se_download_impossivel(copia):
    """Sem modelo local e com repo inexistente, o instalador deve falhar (exit != 0)."""
    cfg = {"models": [{"nome": "x", "repo": "nao-existe/nao-existe", "arquivo": "x.gguf"}]}
    (copia / "models.json").write_text(json.dumps(cfg), encoding="utf-8")
    r = ps(["-File", str(copia / "install.ps1"), "-Only", "models"])
    assert r.returncode != 0
    assert "Concluido" not in r.stdout


# ---------- instalacao real (internet) ----------


def test_venv_falha_sem_pyproject(copia):
    """Sem pyproject.toml o ``uv sync`` falha e o instalador deve propagar o erro."""
    if shutil.which("uv") is None:
        pytest.skip("uv indisponivel")
    r = ps(["-File", str(copia / "install.ps1"), "-Only", "venv"], timeout=120)
    assert r.returncode != 0
    assert "Concluido" not in r.stdout


def test_pyproject_tem_dependencias_e_lock():
    texto = (RAIZ / "pyproject.toml").read_text(encoding="utf-8")
    for item in ("httpx", "neo4j", "python-dotenv", "ruff", "pytest"):
        assert item in texto
    assert (RAIZ / "uv.lock").is_file()


@pytest.mark.instalacao
def test_venv_e_criado_e_funciona(copia):
    if shutil.which("uv") is None:
        pytest.skip("uv indisponivel")
    raiz = copia.parent
    (raiz / "pyproject.toml").write_text(
        '[project]\nname = "t"\nversion = "0"\nrequires-python = ">=3.12"\n'
        'dependencies = ["httpx"]\n[tool.uv]\npackage = false\n',
        encoding="utf-8",
    )
    r = ps(["-File", str(copia / "install.ps1"), "-Only", "venv"], timeout=600)
    assert r.returncode == 0, r.stdout + r.stderr
    py = raiz / ".venv" / "Scripts" / "python.exe"
    assert py.is_file()
    out = subprocess.run(
        [str(py), "-c", "import httpx; print(httpx.__version__)"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert out.returncode == 0, out.stderr
    # segunda execucao (idempotente)
    assert ps(["-File", str(copia / "install.ps1"), "-Only", "venv"], timeout=600).returncode == 0


@pytest.mark.instalacao
def test_release_do_llama_cpp_tem_pacote_windows():
    import httpx

    rels = httpx.get(
        "https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=10",
        headers={"User-Agent": "teste"},
        timeout=30,
    ).json()
    nomes = [a["name"] for rel in rels for a in rel["assets"]]
    assert any(re.search(r"^llama-.*bin-win-cpu-x64.*\.zip$", n) for n in nomes), nomes


@pytest.mark.instalacao
def test_url_do_neo4j_responde():
    import httpx

    ver = "5.26.0"
    r = httpx.head(
        f"https://dist.neo4j.org/neo4j-community-{ver}-windows.zip",
        follow_redirects=True,
        timeout=30,
    )
    assert r.status_code == 200


@pytest.mark.instalacao
@pytest.mark.parametrize("m", modelos(), ids=lambda m: m["arquivo"])
def test_url_do_modelo_responde(m):
    import httpx

    r = httpx.head(
        f"https://huggingface.co/{m['repo']}/resolve/main/{m['arquivo']}",
        follow_redirects=True,
        timeout=30,
    )
    assert r.status_code == 200
