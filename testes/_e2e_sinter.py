"""Sonda descartavel: teste de ponta a ponta da especificacao pela API real (via proxy do Vite)."""

import sys
import time

import httpx

from backend.sinter.repositorio import RepositorioSinter
from dados.conexao import ConfigNeo4j, criar_driver
from testes.unit.sinter_falsos import cadastro_sem_area, ler_amostra

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5173"
ALVO = "01.02.0018.0545.001"
c = httpx.Client(base_url=BASE, timeout=600)

print("status assistente:", c.get("/api/assistente/status").json())
r = c.post(
    "/api/importacoes",
    files={
        "cadastro": ("cadastro_copia.csv", cadastro_sem_area(ALVO), "text/csv"),
        "lotes": ("lotes.geojson", ler_amostra("lotes.geojson"), "application/geo+json"),
        "referencia": (
            "cadastro_original.csv",
            ler_amostra("cadastro_imobiliario.csv"),
            "text/csv",
        ),
    },
)
print("importacao:", r.status_code, r.json())
imp = r.json()["id"]
try:
    dados = c.get(f"/api/importacoes/{imp}/imoveis").json()
    print("contadores:", dados["contadores"])
    alvo = next(i for i in dados["imoveis"] if i["identificador"] == ALVO)
    print(
        "alvo:", alvo["status"], [p["id"] for p in alvo["pendencias"]], "bbox", alvo["mapa"]["bbox"]
    )

    t = time.perf_counter()
    e = c.post(
        "/api/assistente/explicar",
        json={"importacao_id": imp, "inscricao": ALVO, "pendencia_id": "PRED-001"},
    ).json()
    print(f"\nexplicar ({time.perf_counter() - t:.1f}s, modelo {e['model']}):")
    print("  explicacao:", e["explicacao"])
    print("  proxima_acao:", e["proxima_acao"])
    print("  valor_sugerido:", e["valor_sugerido"], "| fonte:", e["fonte_sugestao"])
    print("  fonte regra:", e["fonte"]["titulo"])
    print(
        "  contexto:", [(x["rotulo"], x["tipo"]) for x in e["context"]], "| avisos:", e["warnings"]
    )

    p = c.patch(
        f"/api/importacoes/{imp}/imoveis/{ALVO}",
        json={
            "campo": "area_construida",
            "valor": e["valor_sugerido"],
            "fonte": e["fonte_sugestao"],
        },
    ).json()
    print(
        "\ncorrecao: resolvidas",
        p["resolvidas"],
        "novas",
        p["novas"],
        "status",
        p["imovel"]["status"],
    )
    print(
        "historico:",
        [(h["valor_anterior"], h["valor_novo"], h["fonte"]) for h in p["imovel"]["correcoes"]],
    )

    for pergunta in (
        "Por que este imóvel ainda não recebe o CIB?",
        "Qual a receita de bolo de cenoura?",
    ):
        t = time.perf_counter()
        q = c.post(
            "/api/assistente/perguntar",
            json={"importacao_id": imp, "inscricao": ALVO, "pergunta": pergunta},
        ).json()
        print(f"\nP: {pergunta} ({time.perf_counter() - t:.1f}s)\nR: {q['answer']}")
        print("  fontes:", [(x["rotulo"], x["tipo"]) for x in q["context"]])
finally:
    driver = criar_driver(ConfigNeo4j.do_ambiente())
    print("\nlimpeza: nos removidos", RepositorioSinter(driver).remover_importacao(imp))
    driver.close()
