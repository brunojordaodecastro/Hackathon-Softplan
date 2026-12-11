"""Verifica se os servicos locais (llama.cpp e Neo4j) respondem de verdade."""

import os
import sys
from pathlib import Path

import httpx
from dotenv import load_dotenv
from neo4j import GraphDatabase

load_dotenv(Path(__file__).resolve().parent.parent / ".env")


def check(nome, fn):
    try:
        print(f"OK   {nome:<26} {fn()}")
        return True
    except Exception as e:  # noqa: BLE001
        print(f"ERRO {nome:<26} {type(e).__name__}: {e}")
        return False


def chat(url):
    r = httpx.post(
        f"{url}/v1/chat/completions",
        timeout=120,
        json={"max_tokens": 20, "messages": [{"role": "user", "content": "Responda apenas: OK"}]},
    )
    r.raise_for_status()
    return repr(r.json()["choices"][0]["message"]["content"].strip()[:40])


def embedding(url):
    r = httpx.post(f"{url}/v1/embeddings", timeout=60, json={"input": ["teste"]})
    r.raise_for_status()
    return f"dim={len(r.json()['data'][0]['embedding'])}"


def rerank(url):
    r = httpx.post(
        f"{url}/v1/rerank",
        timeout=60,
        json={
            "query": "capital do Brasil",
            "documents": ["Brasilia e a capital do Brasil", "Gatos gostam de dormir"],
        },
    )
    r.raise_for_status()
    s = {x["index"]: x["relevance_score"] for x in r.json()["results"]}
    return f"relevante={s[0]:.2f} irrelevante={s[1]:.2f}"


def neo4j():
    with GraphDatabase.driver(
        os.environ["NEO4J_URI"], auth=(os.environ["NEO4J_USER"], os.environ["NEO4J_PASSWORD"])
    ) as d:
        d.verify_connectivity()
        return f"RETURN 1 -> {d.execute_query('RETURN 1 AS ok').records[0]['ok']}"


if __name__ == "__main__":
    e = os.environ.get
    resultados = [
        check(
            f"chat {e('CHAT_URL', 'http://127.0.0.1:8080')}",
            lambda: chat(e("CHAT_URL", "http://127.0.0.1:8080")),
        ),
        check(f"embedding {e('EMBEDDING_URL')}", lambda: embedding(e("EMBEDDING_URL"))),
        check(
            f"rerank rapido {e('RERANK_FAST_URL', 'http://127.0.0.1:8083')}",
            lambda: rerank(e("RERANK_FAST_URL", "http://127.0.0.1:8083")),
        ),
        check(
            f"rerank denso {e('RERANK_DENSE_URL', 'http://127.0.0.1:8082')}",
            lambda: rerank(e("RERANK_DENSE_URL", "http://127.0.0.1:8082")),
        ),
        check(f"neo4j {e('NEO4J_URI')}", neo4j),
    ]
    sys.exit(0 if all(resultados) else 1)
