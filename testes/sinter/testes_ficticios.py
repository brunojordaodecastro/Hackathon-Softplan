"""Bateria de casos fictícios de borda para o validar.py.

python testes/sinter/testes_ficticios.py
Cada caso parte de um imóvel correto e muda um detalhe. "espera" = regras que DEVEM aparecer
(conjunto vazio = deve passar limpo). Nenhum dado real: inscrições, ruas e lotes são inventados.
"""

import copy
import json
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ))  # roda como script, da raiz ou de qualquer pasta
from backend.sinter import validar as v  # noqa: E402  (depois do sys.path)

BASE = {
    "DadosGeraisImovel": {
        "inscricaoImobiliaria": "99.01.0001.0001.001",
        "tipoImovel": 2,
        "tpArquitetonico": 1,
        "destinacaoImovel": 1,
        "areaTerreno": 360.0,
        "areaConstruida": 120.0,
        "anoConstrutivo": 2005,
        "idParcela": "FIC-0001",
        "temBairro": True,
    },
    "EnderecoImovel": {
        "tipoLogradouro": 250,
        "nomeLogradouro": "DAS ARAUCARIAS",
        "numeroImovel": "10",
        "bairro": "CENTRO",
        "cep": "89280000",
    },
}
LOTES = {"FIC-0001": 360.0}


def caso(nome, espera, dg=None, end=None, apagar=(), extra=None):
    r = copy.deepcopy(BASE)
    r["DadosGeraisImovel"].update(dg or {})
    r["EnderecoImovel"].update(end or {})
    for c in apagar:
        r["DadosGeraisImovel"].pop(c, None)
        r["EnderecoImovel"].pop(c, None)
    r.update(extra or {})
    return nome, r, set(espera)


CASOS = [
    caso("base correta", []),
    caso("formato de envio {operacao, ui}", [], extra={}),  # embrulhado abaixo
    # --- tipos vindos de CSV/planilha (texto no lugar de número)
    caso("tipoImovel '2' (texto)", [], dg={"tipoImovel": "2"}),
    caso(
        "tipoImovel '1' (texto) com área construída", ["R03", "R04", "R05"], dg={"tipoImovel": "1"}
    ),
    caso("tipoLogradouro '250' (texto)", [], end={"tipoLogradouro": "250"}),
    caso("tipoLogradouro '0250' (zero à esquerda)", [], end={"tipoLogradouro": "0250"}),
    caso("tipoLogradouro true (booleano)", ["R12"], end={"tipoLogradouro": True}),
    caso("tipoLogradouro 312", ["R12"], end={"tipoLogradouro": 312}),
    caso("tipoLogradouro 'RUA' (nome no lugar do código)", ["R12"], end={"tipoLogradouro": "RUA"}),
    caso("areaTerreno '360,5' (vírgula decimal)", ["R07"], dg={"areaTerreno": "360,5"}),
    caso("areaTerreno NaN (célula vazia do pandas)", ["R07"], dg={"areaTerreno": float("nan")}),
    caso("areaTerreno negativa", ["R07"], dg={"areaTerreno": -10}),
    caso("areaTerreno true (booleano)", ["R07"], dg={"areaTerreno": True}),
    # --- área construída
    caso("predial com areaConstruida 0", ["R04"], dg={"areaConstruida": 0}),
    caso("predial com areaConstruida negativa", ["R04"], dg={"areaConstruida": -50}),
    caso("predial com areaConstruida NaN", ["R04"], dg={"areaConstruida": float("nan")}),
    caso("predial com areaConstruida texto 'abc'", ["R04"], dg={"areaConstruida": "abc"}),
    caso(
        "territorial correto",
        [],
        dg={"tipoImovel": 1},
        apagar=("tpArquitetonico", "areaConstruida", "anoConstrutivo"),
    ),
    caso(
        "territorial com areaConstruida 0",
        ["R04"],
        dg={"tipoImovel": 1, "areaConstruida": 0},
        apagar=("tpArquitetonico", "anoConstrutivo"),
    ),
    # --- bairro / temBairro
    caso("bairro com 31 caracteres", ["R10"], end={"bairro": "A" * 31}),
    caso(
        "temBairro 'false' (texto) e sem bairro", [], dg={"temBairro": "false"}, apagar=("bairro",)
    ),
    caso(
        "temBairro 'true' (texto) e sem bairro",
        ["R10"],
        dg={"temBairro": "true"},
        apagar=("bairro",),
    ),
    caso("temBairro false e sem bairro", [], dg={"temBairro": False}, apagar=("bairro",)),
    caso("bairro só com espaços", ["R10"], end={"bairro": "   "}),
    # --- CEP
    caso("CEP com hífen", ["R11"], end={"cep": "89280-000"}),
    caso("CEP número inteiro", [], end={"cep": 89280000}),
    caso("CEP 00000000", ["R11"], end={"cep": "00000000"}),
    caso("CEP com 9 dígitos", ["R11"], end={"cep": "892800001"}),
    caso("CEP com espaço no fim", ["R11"], end={"cep": "89280000 "}),
    # --- texto
    caso("nomeLogradouro só espaços", ["R09"], end={"nomeLogradouro": "  "}),
    caso("nomeLogradouro com 301 caracteres", ["R09"], end={"nomeLogradouro": "B" * 301}),
    caso("inscrição com 46 caracteres", ["R01"], dg={"inscricaoImobiliaria": "9" * 46}),
    # --- domínios
    caso("tpArquitetonico 12 (o do exemplo do manual)", ["R03"], dg={"tpArquitetonico": 12}),
    caso("destinacaoImovel 18", ["R06"], dg={"destinacaoImovel": 18}),
    caso("tipoImovel 4", ["R02"], dg={"tipoImovel": 4}),
    caso("tipo 3 sem BICE", ["R08"], dg={"tipoImovel": 3}),
    # --- dados pessoais nunca podem atrapalhar nem vazar
    caso(
        "com bloco Titular (CPF fictício)",
        [],
        extra={"Titular": {"cpf": "00000000000", "nome": "FULANO FICTICIO"}},
    ),
    # --- mapa
    caso(
        "lote ausente no mapa",
        ["G03"],
        dg={"idParcela": "FIC-9999", "inscricaoImobiliaria": "99.01.0001.9999.001"},
    ),
    caso("área 25% maior que o lote", ["G01"], dg={"areaTerreno": 450.0}),
    caso("área 15% maior que o lote (dentro da tolerância)", [], dg={"areaTerreno": 414.0}),
]
# o caso 2 vai no formato de envio por arquivo
CASOS[1] = (CASOS[1][0], {"operacao": "I", "ui": copy.deepcopy(BASE)}, set())


def rodar():
    v.AREAS_MAPA.clear()
    v.AREAS_MAPA.update(LOTES)
    v.LOTES_CARREGADOS[0] = True
    erros = 0
    for nome, reg, espera in CASOS:
        try:
            falhas = v.checar(reg)
            obtido = {f["regra"] for f in falhas}
            vazou = "FULANO" in json.dumps(falhas) or "00000000000" in json.dumps(falhas)
        except Exception as e:  # o validador não pode quebrar com dado ruim
            obtido, vazou = {f"EXCEÇÃO {type(e).__name__}: {e}"}, False
        ok = obtido == espera and not vazou
        erros += not ok
        print(
            f"{'✔' if ok else '✘'} {nome:48} esperado={sorted(espera) or '-'}"
            f" obtido={sorted(obtido) or '-'}"
            f"{'  VAZOU DADO PESSOAL' if vazou else ''}"
        )
    print(f"\n{len(CASOS) - erros}/{len(CASOS)} casos corretos")
    return erros


if __name__ == "__main__":
    sys.exit(1 if rodar() else 0)
