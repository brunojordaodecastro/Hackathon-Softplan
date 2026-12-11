"""Bateria de falhas fictícias para caçar bugs no validar.py.

python testes/sinter/testes_falhas.py            # casos manuais + 5.000 combinações aleatórias
python testes/sinter/testes_falhas.py 20000      # mais combinações

Parte 1: cada mutação muda UM "pedaço" do imóvel e diz quais regras devem disparar.
Parte 2 (fuzz): sorteia de 1 a 5 mutações de pedaços diferentes no mesmo imóvel;
o esperado é a soma das regras de cada uma. Qualquer diferença ou exceção é bug.
Parte 3: problemas de arquivo (rodando o validar.py de verdade).
Tudo inventado: nenhuma inscrição, rua ou pessoa real.
"""

import copy
import json
import os
import random
import subprocess
import sys
import tempfile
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
DG, END = "DadosGeraisImovel", "EnderecoImovel"


def m(nome, espera, dg=None, end=None, apagar=()):
    return {"nome": nome, "espera": set(espera), "dg": dg or {}, "end": end or {}, "apagar": apagar}


# Cada pedaço agrupa campos que interagem; o fuzz nunca sorteia duas mutações do mesmo pedaço.
PEDACOS = {
    "edificacao": [  # tipoImovel + tpArquitetonico + areaConstruida + ano + bice
        m("tipoImovel ausente", ["R02"], apagar=("tipoImovel",)),
        m("tipoImovel None", ["R02"], dg={"tipoImovel": None}),
        m("tipoImovel ' 2 ' com espaços", [], dg={"tipoImovel": " 2 "}),
        m("tipoImovel 2.0 (int virou float no pandas)", [], dg={"tipoImovel": 2.0}),
        m("tipoImovel 2.5", ["R02"], dg={"tipoImovel": 2.5}),
        m("tipoImovel 0", ["R02"], dg={"tipoImovel": 0}),
        m("tipoImovel 'PREDIAL' (nome no lugar do código)", ["R02"], dg={"tipoImovel": "PREDIAL"}),
        m("tipoImovel true", ["R02"], dg={"tipoImovel": True}),
        m(
            "territorial com tpArquitetonico",
            ["R03"],
            dg={"tipoImovel": 1},
            apagar=("areaConstruida", "anoConstrutivo"),
        ),
        m(
            "territorial com ano",
            ["R05"],
            dg={"tipoImovel": 1},
            apagar=("areaConstruida", "tpArquitetonico"),
        ),
        m("territorial com tudo de predial", ["R03", "R04", "R05"], dg={"tipoImovel": 1}),
        m(
            "predial sem tpArquitetonico e sem área",
            ["R03", "R04"],
            apagar=("tpArquitetonico", "areaConstruida"),
        ),
        m("predial sem ano (permitido)", [], apagar=("anoConstrutivo",)),
        m("ano 2099 (futuro)", ["P01"], dg={"anoConstrutivo": 2099}),
        m("ano 198 (faltou dígito)", ["P01"], dg={"anoConstrutivo": 198}),
        m("ano 1800 (limite)", [], dg={"anoConstrutivo": 1800}),
        m("tpArquitetonico 0", ["R03"], dg={"tpArquitetonico": 0}),
        m("tpArquitetonico '01' (texto com zero)", [], dg={"tpArquitetonico": "01"}),
        m("tpArquitetonico 1.0 (pandas)", [], dg={"tpArquitetonico": 1.0}),
        m("areaConstruida inf", ["R04"], dg={"areaConstruida": float("inf")}),
        m("areaConstruida lista [120]", ["R04"], dg={"areaConstruida": [120]}),
        m("areaConstruida '120.5' (texto com ponto)", ["R04"], dg={"areaConstruida": "120.5"}),
        m(
            "tipo 3 sem BICE",
            ["R08"],
            dg={"tipoImovel": 3},
            apagar=("tpArquitetonico", "areaConstruida", "anoConstrutivo"),
        ),
        m(
            "tipo 3 com BICE inválido 99",
            ["R08"],
            dg={"tipoImovel": 3, "bice": 99},
            apagar=("tpArquitetonico", "areaConstruida", "anoConstrutivo"),
        ),
        m("predial com BICE inválido", ["R08"], dg={"bice": 99}),
    ],
    "terreno": [  # areaTerreno (mexe também na G01)
        m("areaTerreno ausente", ["R07"], apagar=("areaTerreno",)),
        m("areaTerreno 0", ["R07"], dg={"areaTerreno": 0}),
        m("areaTerreno inf", ["R07"], dg={"areaTerreno": float("inf")}),
        m("areaTerreno -inf", ["R07"], dg={"areaTerreno": float("-inf")}),
        m("areaTerreno '360' (texto)", ["R07"], dg={"areaTerreno": "360"}),
        m("areaTerreno {} (objeto)", ["R07"], dg={"areaTerreno": {}}),
        m("areaTerreno 3.600.000 (digitou errado)", ["G01"], dg={"areaTerreno": 3600000.0}),
        m("areaTerreno 36 (faltou um zero)", ["G01"], dg={"areaTerreno": 36.0}),
        m("areaTerreno 360 inteiro", [], dg={"areaTerreno": 360}),
    ],
    "bairro": [
        m("temBairro ausente e sem bairro", [], apagar=("temBairro", "bairro")),
        m("temBairro 1 (inteiro) e sem bairro", ["R10"], dg={"temBairro": 1}, apagar=("bairro",)),
        m("temBairro 0 (inteiro) e sem bairro", [], dg={"temBairro": 0}, apagar=("bairro",)),
        m("temBairro 'S' e sem bairro", ["R10"], dg={"temBairro": "S"}, apagar=("bairro",)),
        m("temBairro 'talvez'", ["R13"], dg={"temBairro": "talvez"}),
        m("temBairro 2", ["R13"], dg={"temBairro": 2}),
        m("bairro None com temBairro true", ["R10"], end={"bairro": None}),
        m("bairro com 30 caracteres (limite)", [], end={"bairro": "B" * 30}),
        m(
            "bairro com acento e 30 caracteres",
            [],
            end={"bairro": "SÃO JOÃO DA BOA VISTA DO NORTE"[:30]},
        ),
        m("bairro numérico 123", [], end={"bairro": 123}),
    ],
    "cep": [
        m("CEP ausente", ["R11"], apagar=("cep",)),
        m("CEP None", ["R11"], end={"cep": None}),
        m("CEP 89280000.0 (float do pandas)", ["R11"], end={"cep": 89280000.0}),
        m("CEP 1310100 (inteiro que perdeu o zero)", ["R11"], end={"cep": 1310100}),
        m("CEP '01310100' (SP, válido)", [], end={"cep": "01310100"}),
        m("CEP com letra", ["R11"], end={"cep": "8928O000"}),
        m("CEP com ponto 89.280-000", ["R11"], end={"cep": "89.280-000"}),
        m("CEP com dígito árabe-índico", ["R11"], end={"cep": "٨٩٢٨٠٠٠٠"}),
        m("CEP com quebra de linha", ["R11"], end={"cep": "89280000\n"}),
        m("CEP true", ["R11"], end={"cep": True}),
    ],
    "logradouro": [
        m("tipoLogradouro ausente", ["R12"], apagar=("tipoLogradouro",)),
        m("tipoLogradouro 0", ["R12"], end={"tipoLogradouro": 0}),
        m("tipoLogradouro 311 (limite)", [], end={"tipoLogradouro": 311}),
        m("tipoLogradouro 250.0 (pandas)", [], end={"tipoLogradouro": 250.0}),
        m("tipoLogradouro 250.5", ["R12"], end={"tipoLogradouro": 250.5}),
        m("tipoLogradouro -1", ["R12"], end={"tipoLogradouro": -1}),
        m("tipoLogradouro '-1' (texto)", ["R12"], end={"tipoLogradouro": "-1"}),
        m("nomeLogradouro ausente", ["R09"], apagar=("nomeLogradouro",)),
        m("nomeLogradouro com 300 caracteres (limite)", [], end={"nomeLogradouro": "C" * 300}),
        m("nomeLogradouro com acento", [], end={"nomeLogradouro": "JOÃO PESSOA"}),
        m("nomeLogradouro com tab", ["R09"], end={"nomeLogradouro": "\t"}),
    ],
    "inscricao": [
        m(
            "inscrição ausente (lote acha pelo idParcela)",
            ["R01"],
            apagar=("inscricaoImobiliaria",),
        ),
        m("inscrição com 45 caracteres (limite)", [], dg={"inscricaoImobiliaria": "9" * 45}),
        m("inscrição numérica (int)", [], dg={"inscricaoImobiliaria": 990100010001}),
    ],
    "destinacao": [
        m("destinação ausente (opcional)", [], apagar=("destinacaoImovel",)),
        m("destinação 17 (limite)", [], dg={"destinacaoImovel": 17}),
        m("destinação 0", ["R06"], dg={"destinacaoImovel": 0}),
        m("destinação 'RESIDENCIAL'", ["R06"], dg={"destinacaoImovel": "RESIDENCIAL"}),
    ],
    "lote": [
        m("sem idParcela e inscrição fora do mapa", ["G03"], apagar=("idParcela",)),
        m("idParcela inexistente", ["G03"], dg={"idParcela": "FIC-XXXX"}),
    ],
}

# Estruturas quebradas: não combinam com nada, testadas sozinhas
ESTRUTURA = [
    # P02 depende da área construída E do terreno: testada isolada
    ("área construída 12000 em terreno 360 (33x)", None, {"P02"}),
    ("área construída 3600 em terreno 360 (10x, limite)", None, set()),
    ("registro vazio {}", {}, {"R01", "R02", "R07", "R09", "R11", "R12", "G03"}),
    ("DadosGeraisImovel como lista", {DG: [1, 2], END: BASE[END]}, {"R01", "R02", "R07", "G03"}),
    (
        "EnderecoImovel como texto (temBairro=true sem bairro também falha)",
        {DG: BASE[DG], END: "RUA X"},
        {"R09", "R10", "R11", "R12"},
    ),
    (
        "ui como texto",
        {"operacao": "I", "ui": "x"},
        {"R01", "R02", "R07", "R09", "R11", "R12", "G03"},
    ),
    ("inclusão no formato {operacao, ui}", {"operacao": "I", "ui": BASE}, set()),
    ("alteração sem DadosGeo (apaga vínculos)", {"operacao": "A", "ui": BASE}, {"G02"}),
    ("alteração com DadosGeo {}", {"operacao": "A", "ui": {**BASE, "DadosGeo": {}}}, {"G02"}),
    ("alteração com DadosGeo null", {"operacao": "A", "ui": {**BASE, "DadosGeo": None}}, {"G02"}),
    (
        "alteração com DadosGeo preenchido",
        {"operacao": "A", "ui": {**BASE, "DadosGeo": {"idLotePoligono": ["P1"]}}},
        set(),
    ),
    (
        "bloco Titular + ITBI com dados fictícios",
        {
            **BASE,
            "Titular": {"cpf": "00000000000", "nome": "FULANO FICTICIO"},
            "ITBI": {"valor": 1},
        },
        set(),
    ),
    (
        "Titular com tipoImovel 1 dentro (não pode contaminar)",
        {**BASE, "Titular": {"tipoImovel": 1, "cep": "x"}},
        set(),
    ),
    (
        "campos no nível de cima, sem blocos",
        {**BASE[DG], **BASE[END]},
        {"R01", "R02", "R07", "R09", "R11", "R12", "G03"},
    ),
]


def montar(muts):  # noqa
    r = copy.deepcopy(BASE)
    for mu in muts:
        r[DG].update(mu["dg"])
        r[END].update(mu["end"])
        for c in mu["apagar"]:
            r[DG].pop(c, None)
            r[END].pop(c, None)
    return r


def avaliar(reg):
    try:
        falhas = v.checar(reg)
        txt = json.dumps(falhas, ensure_ascii=False, default=str)
        if "FULANO" in txt or "00000000000" in txt:
            return {"VAZOU DADO PESSOAL"}
        return {f["regra"] for f in falhas}
    except Exception as e:
        return {f"EXCEÇÃO {type(e).__name__}: {e}"}


def parte3_arquivo():
    """Roda o validar.py de verdade com arquivos ruins; não pode cair."""
    casos = {
        "arquivo vazio": "",
        "só linhas em branco": "\n\n  \n",
        "BOM + CRLF do Windows": "﻿" + json.dumps(BASE) + "\r\n",
        "JSON quebrado no meio": json.dumps(BASE) + '\n{"a": \n',
        "lista no lugar de objeto": "[1,2]\n",
        "número solto": "42\n",
        "texto solto": "abc\n",
        "inscrição repetida com espaço no fim": json.dumps(BASE)
        + "\n"
        + json.dumps(montar([m("", [], dg={"inscricaoImobiliaria": "99.01.0001.0001.001 "})]))
        + "\n",
        "latin-1 (Excel antigo)": None,
    }
    erros = 0
    with tempfile.TemporaryDirectory() as tmp:
        for nome, conteudo in casos.items():
            p = os.path.join(tmp, "a.ndjson")
            if conteudo is None:
                reg = montar([m("", [], end={"bairro": "SÃO JOSÉ"})])
                with open(p, "wb") as arq:
                    arq.write(json.dumps(reg, ensure_ascii=False).encode("latin-1") + b"\n")
            else:
                with open(p, "w", encoding="utf-8", newline="") as arq:
                    arq.write(conteudo)
            r = subprocess.run(
                [
                    sys.executable,
                    str(RAIZ / "backend" / "sinter" / "validar.py"),
                    "--arquivo",
                    p,
                    "--saida",
                    os.path.join(tmp, "prontos.ndjson"),
                ],
                capture_output=True,
                text=True,
                cwd=tmp,
            )
            ok = r.returncode == 0 and "Traceback" not in r.stderr
            if nome.startswith("inscrição repetida"):
                ok = ok and "D01" in r.stdout
            erros += not ok
            motivo = "" if ok else (r.stderr.strip().splitlines() or ["sem D01"])[-1]
            print(f"{'✔' if ok else '✘'} arquivo: {nome:40} {motivo}")
    return erros, len(casos)


def main(n_fuzz):
    v.AREAS_MAPA.clear()
    v.AREAS_MAPA.update(LOTES)
    v.LOTES_CARREGADOS[0] = True
    erros = total = 0
    print("== Parte 1: uma falha por vez")
    for pedaco, muts in PEDACOS.items():
        for mu in muts:
            obt = avaliar(montar([mu]))
            total += 1
            ok = obt == mu["espera"]
            erros += not ok
            if not ok:
                print(
                    f"✘ [{pedaco}] {mu['nome']:50} esperado={sorted(mu['espera']) or '-'}"
                    f" obtido={sorted(obt) or '-'}"
                )
    for nome, reg, espera in ESTRUTURA:
        if reg is None:
            reg = montar([m("", [], dg={"areaConstruida": 12000.0 if "12000" in nome else 3600.0})])
        obt = avaliar(reg)
        total += 1
        ok = obt == espera
        erros += not ok
        if not ok:
            print(
                f"✘ [estrutura] {nome:50} esperado={sorted(espera) or '-'}"
                f" obtido={sorted(obt) or '-'}"
            )
    print(f"{total - erros}/{total} corretos")

    print(f"\n== Parte 2: {n_fuzz} imóveis com 1 a 5 falhas combinadas")
    rnd = random.Random(42)
    falhas_fuzz, exemplos = 0, {}
    for _ in range(n_fuzz):
        escolhidos = rnd.sample(list(PEDACOS), rnd.randint(1, 5))
        muts = [rnd.choice(PEDACOS[p]) for p in escolhidos]
        espera = set().union(*(mu["espera"] for mu in muts))
        if "G03" in espera:  # sem lote no mapa não há área para comparar
            espera.discard("G01")
        obt = avaliar(montar(muts))
        if obt != espera:
            falhas_fuzz += 1
            chave = " + ".join(sorted(mu["nome"] for mu in muts))
            exemplos.setdefault(chave, (sorted(espera), sorted(obt)))
    print(f"{n_fuzz - falhas_fuzz}/{n_fuzz} combinações corretas")
    for k, (e, o) in list(exemplos.items())[:15]:
        print(f"✘ {k}\n    esperado={e} obtido={o}")

    print("\n== Parte 3: arquivos ruins")
    e3, t3 = parte3_arquivo()
    print(f"{t3 - e3}/{t3} corretos")
    return erros + falhas_fuzz + e3


if __name__ == "__main__":
    sys.exit(1 if main(int(sys.argv[1]) if len(sys.argv) > 1 else 5000) else 0)
