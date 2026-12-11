"""Compara o resultado do validador com um gabarito.csv.

O gabarito tem as colunas inscricaoImobiliaria, campo e resultado_esperado.

python testes/sinter/comparar_gabarito.py PASTA_DA_BASE
(a pasta tem inclusoes.ndjson, lotes.geojson e gabarito.csv)
Imóveis fora do gabarito com pendência aparecem como "achados extras" (não contam como erro).
"""

import csv
import json
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ))  # roda como script, da raiz ou de qualquer pasta
from backend.sinter import validar as v  # noqa: E402  (depois do sys.path)

base = sys.argv[1]
v.AREAS_MAPA.clear()
v.AREAS_MAPA.update(v.carregar_lotes(f"{base}/lotes.geojson"))
v.LOTES_CARREGADOS[0] = True
achados = {}
with open(f"{base}/inclusoes.ndjson", encoding="utf-8") as linhas:
    for linha in linhas:
        reg = json.loads(linha)
        ins = v.desembrulhar(reg)["DadosGeraisImovel"]["inscricaoImobiliaria"]
        achados[ins] = v.checar(reg)
# o gabarito pode citar um imóvel que só existe no CSV/mapa (ex.: polígono ausente)
with open(f"{base}/gabarito.csv", encoding="utf-8-sig") as arq:
    gab = list(csv.DictReader(arq))
acertos = 0
for g in gab:
    campos = {f["campo"] for f in achados.get(g["inscricaoImobiliaria"], [])}
    ok = g["campo"] in campos
    acertos += ok
    print(
        f"{'✔' if ok else '✘'} {g['inscricaoImobiliaria']:22}"
        f" esperado {g['resultado_esperado']:26} campo={g['campo']:15}"
        f" detectado={sorted(campos) or '-'}"
    )
extras = {
    k: [f["regra"] for f in fs]
    for k, fs in achados.items()
    if fs and k not in {g["inscricaoImobiliaria"] for g in gab}
}
print(f"\nAcerto no gabarito: {acertos}/{len(gab)}")
print(f"Achados extras (fora do gabarito): {extras}")
