"""Compara o resultado do validador com um gabarito.csv (inscricaoImobiliaria, campo, resultado_esperado).

python comparar_gabarito.py PASTA_DA_BASE      (a pasta tem inclusoes.ndjson, lotes.geojson e gabarito.csv)
Imóveis fora do gabarito com pendência aparecem como "achados extras" (não contam como erro).
"""
import csv, json, sys
import validar as v

base = sys.argv[1]
v.AREAS_MAPA.clear(); v.AREAS_MAPA.update(v.carregar_lotes(f"{base}/lotes.geojson")); v.LOTES_CARREGADOS[0] = True
achados = {}
for linha in open(f"{base}/inclusoes.ndjson", encoding="utf-8"):
    reg = json.loads(linha)
    ins = v.desembrulhar(reg)["DadosGeraisImovel"]["inscricaoImobiliaria"]
    achados[ins] = v.checar(reg)
# o gabarito pode citar um imóvel que só existe no CSV/mapa (ex.: polígono ausente)
gab = list(csv.DictReader(open(f"{base}/gabarito.csv", encoding="utf-8-sig")))
acertos = 0
for g in gab:
    campos = {f["campo"] for f in achados.get(g["inscricaoImobiliaria"], [])}
    ok = g["campo"] in campos
    acertos += ok
    print(f"{'✔' if ok else '✘'} {g['inscricaoImobiliaria']:22} esperado {g['resultado_esperado']:26} campo={g['campo']:15} detectado={sorted(campos) or '-'}")
extras = {k: [f['regra'] for f in fs] for k, fs in achados.items() if fs and k not in {g['inscricaoImobiliaria'] for g in gab}}
print(f"\nAcerto no gabarito: {acertos}/{len(gab)}")
print(f"Achados extras (fora do gabarito): {extras}")
