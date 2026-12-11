"""Garante o padrao de docstrings NumPy em ``backend/`` e ``dados/``.

O ruff (``D`` com ``convention = "numpy"``) confere o formato das secoes, mas
nao exige que elas existam. Este teste exige, em toda funcao e metodo:

* uma descricao do que a funcao faz;
* ``Parameters`` com cada argumento (menos ``self``/``cls``);
* ``Returns`` (ou ``Yields``), mesmo quando o retorno e ``None``.

Excecoes: ``__init__`` (os parametros ficam na docstring da classe, como
recomenda o NumPy), ``@property`` (sem ``Returns``) e metodos de ``Protocol``
(so a descricao).
"""

import ast
import re
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]
ARQUIVOS = sorted([*RAIZ.glob("backend/**/*.py"), *RAIZ.glob("dados/**/*.py")])
_SECAO = re.compile(r"^\s*(Parameters|Returns|Yields|Raises|Attributes)\n\s*-{3,}", re.M)
_BLOCO_PARAMETROS = re.compile(r"Parameters\n\s*-{3,}\n(.*?)(?:\n\s*\n\s*\w+\n\s*-{3,}|\Z)", re.S)
_ITEM = re.compile(r"^\s{0,8}(\*{0,2}\w+(?:\s*,\s*\w+)*)\s*:")


def _documentados(doc):
    bloco = _BLOCO_PARAMETROS.search(doc)
    if not bloco:
        return set()
    nomes = set()
    for linha in bloco.group(1).splitlines():
        m = _ITEM.match(linha)
        if m:
            nomes |= {n.strip().lstrip("*") for n in m.group(1).split(",")}
    return nomes


def _e_protocol(pais):
    return any(
        isinstance(p, ast.ClassDef) and any(getattr(b, "id", "") == "Protocol" for b in p.bases)
        for p in pais
    )


def problemas_do_arquivo(arquivo):
    """Lista as funcoes e classes do arquivo que fogem do padrao."""
    encontrados = []
    nome = arquivo.relative_to(RAIZ).as_posix()
    pilha = [(ast.parse(arquivo.read_text(encoding="utf-8")), [])]
    while pilha:
        no, pais = pilha.pop()
        pilha.extend((filho, [*pais, no]) for filho in ast.iter_child_nodes(no))
        if isinstance(no, ast.ClassDef):
            if not ast.get_docstring(no):
                encontrados.append(f"{nome}:{no.lineno} classe {no.name} sem docstring")
            continue
        if not isinstance(no, ast.FunctionDef | ast.AsyncFunctionDef) or no.name == "__init__":
            continue
        local = f"{nome}:{no.lineno} {no.name}"
        doc = ast.get_docstring(no)
        if not doc:
            encontrados.append(f"{local}: sem docstring")
            continue
        if _e_protocol(pais):
            continue
        secoes = set(_SECAO.findall(doc))
        argumentos = [
            a.arg
            for a in [*no.args.posonlyargs, *no.args.args, *no.args.kwonlyargs]
            if a.arg not in {"self", "cls"}
        ]
        if argumentos and "Parameters" not in secoes:
            encontrados.append(f"{local}: falta 'Parameters' para {argumentos}")
        elif argumentos and (faltando := set(argumentos) - _documentados(doc)):
            encontrados.append(f"{local}: 'Parameters' sem {sorted(faltando)}")
        propriedade = any(getattr(d, "id", "") == "property" for d in no.decorator_list)
        if not propriedade and not {"Returns", "Yields"} & secoes:
            encontrados.append(f"{local}: falta 'Returns'")
    return encontrados


def test_ha_arquivos_para_conferir():
    assert len(ARQUIVOS) > 20


@pytest.mark.parametrize("arquivo", ARQUIVOS, ids=lambda p: p.relative_to(RAIZ).as_posix())
def test_docstrings_numpy_completas(arquivo):
    assert problemas_do_arquivo(arquivo) == []


def test_verificador_detecta_docstring_incompleta(tmp_path, monkeypatch):
    ruim = tmp_path / "backend" / "ruim.py"
    ruim.parent.mkdir()
    ruim.write_text(
        'def soma(a, b):\n    """Soma.\n\n    Parameters\n    ----------\n    a : int\n'
        '        Primeiro.\n    """\n    return a + b\n\n\ndef sem_doc():\n    return 1\n',
        encoding="utf-8",
    )
    monkeypatch.setitem(globals(), "RAIZ", tmp_path)
    problemas = problemas_do_arquivo(ruim)
    assert "backend/ruim.py:1 soma: 'Parameters' sem ['b']" in problemas
    assert "backend/ruim.py:1 soma: falta 'Returns'" in problemas
    assert "backend/ruim.py:12 sem_doc: sem docstring" in problemas
