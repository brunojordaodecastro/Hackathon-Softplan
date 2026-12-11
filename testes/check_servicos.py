"""Verifica se os servicos locais respondem de verdade (Neo4j, llama.cpp e Ollama).

Uso (a partir da raiz do projeto)::

    python testes/check_servicos.py

O reranker 8B so e verificado quando ``BUSCA_USAR_DENSO`` nao for ``false``.
"""

import os
import sys
from pathlib import Path

import httpx
from dotenv import load_dotenv
from neo4j import GraphDatabase

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
load_dotenv(Path(__file__).resolve().parent.parent / ".env")

from backend.busca.config import ler_booleano  # noqa: E402
from backend.chatbot.idioma import parece_portugues  # noqa: E402


def check(nome, fn):
    try:
        print(f"OK   {nome:<40} {fn()}")
        return True
    except Exception as e:  # noqa: BLE001
        print(f"ERRO {nome:<40} {type(e).__name__}: {e}")
        return False


def chat_ollama(url, modelo):
    r = httpx.post(
        f"{url}/api/chat",
        timeout=300,
        json={
            "model": modelo,
            "stream": False,
            "options": {"num_ctx": 4096, "num_predict": 40, "temperature": 0},
            "messages": [
                {"role": "system", "content": "Responda sempre em português do Brasil."},
                {"role": "user", "content": "Em uma frase: o que é um banco de dados?"},
            ],
        },
    )
    r.raise_for_status()
    texto = r.json()["message"]["content"].strip()
    idioma = "pt" if parece_portugues(texto) else "NAO-PT"
    return f"[{idioma}] {texto[:60]!r}"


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
        n = d.execute_query("MATCH (c:Chunk) RETURN count(c) AS n").records[0]["n"]
        return f"conectado, {n} chunks no banco"


if __name__ == "__main__":
    e = os.environ.get
    ollama_url = e("OLLAMA_URL", "http://127.0.0.1:11434")
    modelo = e("CHAT_MODEL", "hf.co/allenai/OLMoE-1B-7B-0125-Instruct-GGUF:Q4_K_M")
    rapido = e("RERANK_FAST_URL", "http://127.0.0.1:8083")
    denso = e("RERANK_DENSE_URL", "http://127.0.0.1:8082")
    resultados = [
        check(f"chat Ollama {ollama_url}", lambda: chat_ollama(ollama_url, modelo)),
        check(f"embedding {e('EMBEDDING_URL')}", lambda: embedding(e("EMBEDDING_URL"))),
        check(f"rerank rapido 0.6B {rapido}", lambda: rerank(rapido)),
    ]
    if ler_booleano(e("BUSCA_USAR_DENSO"), padrao=True):
        resultados.append(check(f"rerank denso 8B {denso}", lambda: rerank(denso)))
    else:
        print(f"--   {'rerank denso 8B ' + denso:<40} pulado (modo demo, BUSCA_USAR_DENSO=false)")
    resultados.append(check(f"neo4j {e('NEO4J_URI')}", neo4j))
    sys.exit(0 if all(resultados) else 1)
