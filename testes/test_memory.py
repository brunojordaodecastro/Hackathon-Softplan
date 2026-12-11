"""Testa a memoria no Neo4j com embeddings reais (Qwen3-Embedding-8B via llama.cpp)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from embedder import embed, embed_one
from memory import Memory

mem = Memory()
mem.driver.verify_connectivity()
print("Conexao OK | dim =", mem.dim)

mem.setup()
mem.clear()

textos = [
    "O usuario prefere respostas curtas em portugues",
    "O projeto usa Neo4j para vetores e busca textual BM25",
    "A senha do banco fica no arquivo .env",
    "O servidor de embedding roda no llama.cpp na porta 8084",
]
for t, v in zip(textos, embed(textos), strict=True):
    mem.add(t, v)

consulta = "qual idioma e tamanho de resposta o usuario gosta?"
qv = embed_one(consulta)
print("vetor  :", [r["text"] for r in mem.search_vector(qv, 2)])
print("texto  :", [r["text"] for r in mem.search_text("neo4j BM25", 2)])
print("hibrido:", [r["text"] for r in mem.search_hybrid("usuario resposta", qv, 3)])

mem.clear()
mem.close()
