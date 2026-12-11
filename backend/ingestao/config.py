"""Configuracao do fluxo de ingestao."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

from dados.conexao import RAIZ_PROJETO


@dataclass(frozen=True)
class ConfigIngestao:
    """Parametros da ingestao.

    Attributes
    ----------
    embedding_url : str
        URL base do ``llama-server`` que roda o modelo de embedding. O mesmo
        servidor e usado para tokenizar, garantindo que a contagem de tokens
        seja a do proprio modelo.
    embedding_dim : int
        Dimensao dos vetores do modelo (4096 para o Qwen3-Embedding-8B).
    tokens_por_chunk : int
        Tamanho fixo de cada chunk, em tokens.
    lote_embedding : int
        Quantidade de chunks enviados por requisicao de embedding.
    timeout_s : float
        Timeout, em segundos, das requisicoes HTTP ao ``llama-server``.
    """

    embedding_url: str = "http://127.0.0.1:8084"
    embedding_dim: int = 4096
    tokens_por_chunk: int = 1024
    lote_embedding: int = 4
    timeout_s: float = 300.0

    @classmethod
    def do_ambiente(cls, arquivo_env: str | Path | None = None) -> ConfigIngestao:
        """Monta a configuracao a partir das variaveis de ambiente.

        Variaveis lidas (todas opcionais; sem elas, valem os padroes da
        classe): ``EMBEDDING_URL``, ``EMBEDDING_DIM``, ``CHUNK_TOKENS``,
        ``EMBEDDING_LOTE`` e ``LLAMA_TIMEOUT_S``.

        Parameters
        ----------
        arquivo_env : str or Path or None, optional
            Caminho do arquivo ``.env``. ``None`` usa o ``.env`` da raiz do
            projeto.

        Returns
        -------
        ConfigIngestao
            Configuracao preenchida.

        Raises
        ------
        ValueError
            Se algum valor numerico for invalido ou menor que 1.
        """
        load_dotenv(arquivo_env or RAIZ_PROJETO / ".env")
        padrao = cls()
        config = cls(
            embedding_url=os.getenv("EMBEDDING_URL", padrao.embedding_url).rstrip("/"),
            embedding_dim=int(os.getenv("EMBEDDING_DIM", padrao.embedding_dim)),
            tokens_por_chunk=int(os.getenv("CHUNK_TOKENS", padrao.tokens_por_chunk)),
            lote_embedding=int(os.getenv("EMBEDDING_LOTE", padrao.lote_embedding)),
            timeout_s=float(os.getenv("LLAMA_TIMEOUT_S", padrao.timeout_s)),
        )
        for nome in ("embedding_dim", "tokens_por_chunk", "lote_embedding", "timeout_s"):
            if getattr(config, nome) < 1:
                raise ValueError(f"{nome} deve ser >= 1")
        return config
