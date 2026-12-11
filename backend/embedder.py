"""Cliente de embeddings para o llama-server (API compativel com OpenAI)."""
import os

import httpx
from dotenv import load_dotenv

load_dotenv()

EMBEDDING_URL = os.getenv("EMBEDDING_URL", "http://127.0.0.1:8084")


def embed(texts: list[str]) -> list[list[float]]:
    r = httpx.post(
        f"{EMBEDDING_URL}/v1/embeddings",
        json={"input": texts, "model": "qwen3-embedding"},
        timeout=120,
    )
    r.raise_for_status()
    data = sorted(r.json()["data"], key=lambda d: d["index"])
    return [d["embedding"] for d in data]


def embed_one(text: str) -> list[float]:
    return embed([text])[0]
