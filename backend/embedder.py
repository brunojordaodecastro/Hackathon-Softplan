"""Cliente de embeddings para o llama-server (API compativel com OpenAI)."""

import os

import httpx
from dotenv import load_dotenv

load_dotenv()

EMBEDDING_URL = os.getenv("EMBEDDING_URL", "http://127.0.0.1:8084")


def embed(texts: list[str]) -> list[list[float]]:
    """Gere os embeddings de uma lista de textos no llama-server.

    Parameters
    ----------
    texts : list[str]
        Textos a vetorizar.

    Returns
    -------
    list[list[float]]
        Um vetor por texto, na mesma ordem da entrada.

    Raises
    ------
    httpx.HTTPStatusError
        Se o servidor responder com status de erro.
    """
    r = httpx.post(
        f"{EMBEDDING_URL}/v1/embeddings",
        json={"input": texts, "model": "qwen3-embedding"},
        timeout=120,
    )
    r.raise_for_status()
    data = sorted(r.json()["data"], key=lambda d: d["index"])
    return [d["embedding"] for d in data]


def embed_one(text: str) -> list[float]:
    """Gere o embedding de um unico texto.

    Parameters
    ----------
    text : str
        Texto a vetorizar.

    Returns
    -------
    list[float]
        Vetor do texto.
    """
    return embed([text])[0]
