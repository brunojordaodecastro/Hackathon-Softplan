"""Configuracao da busca."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

from dados.conexao import RAIZ_PROJETO

INSTRUCAO_PADRAO = "Given a user question, retrieve passages that answer the question"
"""Instrucao de consulta do Qwen3-Embedding (em ingles, como no treino do modelo)."""


@dataclass(frozen=True)
class ConfigBusca:
    """Parametros da busca e do rerank em cascata.

    Fluxo: ``candidatos`` chunks do Neo4j -> reranker rapido (0.6B) mantem
    ``top_rapido`` -> reranker denso (8B) mantem ``top_final``. Com
    ``usar_rerank_denso=False``, o reranker rapido ja entrega os
    ``top_final`` chunks e o 8B nao e chamado.

    Attributes
    ----------
    embedding_url : str
        URL do ``llama-server`` de embedding (vetor da pergunta).
    embedding_dim : int
        Dimensao dos vetores do modelo de embedding.
    rerank_rapido_url : str
        URL do ``llama-server`` com o Qwen3-Reranker-0.6B.
    rerank_denso_url : str
        URL do ``llama-server`` com o Qwen3-Reranker-8B.
    candidatos : int
        Chunks recuperados do Neo4j pela busca hibrida (vetor + BM25).
    top_rapido : int
        Chunks que o reranker rapido repassa ao reranker denso.
    top_final : int
        Chunks entregues ao agente, em ordem de relevancia.
    rrf_k : int
        Constante ``k`` do Reciprocal Rank Fusion. 60 e o valor usual.
    instrucao_consulta : str
        Instrucao prefixada a pergunta antes de gerar o embedding. Vazia
        desliga o prefixo.
    timeout_embedding_s : float
        Timeout, em segundos, da chamada de embedding.
    timeout_rerank_s : float
        Timeout, em segundos, de cada chamada de rerank. O 8B em CPU leva
        cerca de 13 s por chunk de 1024 tokens.
    usar_rerank_denso : bool
        Se ``False``, pula o reranker 8B (modo demo, mais rapido em CPU).
    """

    embedding_url: str = "http://127.0.0.1:8084"
    embedding_dim: int = 4096
    rerank_rapido_url: str = "http://127.0.0.1:8083"
    rerank_denso_url: str = "http://127.0.0.1:8082"
    candidatos: int = 100
    top_rapido: int = 20
    top_final: int = 10
    rrf_k: int = 60
    instrucao_consulta: str = INSTRUCAO_PADRAO
    timeout_embedding_s: float = 120.0
    timeout_rerank_s: float = 1800.0
    usar_rerank_denso: bool = True

    def __post_init__(self) -> None:
        """Valida os tamanhos da cascata.

        Returns
        -------
        None

        Raises
        ------
        ValueError
            Se algum tamanho for menor que 1 ou se a ordem
            ``top_final <= top_rapido <= candidatos`` nao for respeitada.
        """
        for nome in ("candidatos", "top_rapido", "top_final", "rrf_k", "embedding_dim"):
            if getattr(self, nome) < 1:
                raise ValueError(f"{nome} deve ser >= 1")
        if not self.top_final <= self.top_rapido <= self.candidatos:
            raise ValueError(
                f"Esperado top_final <= top_rapido <= candidatos, recebido "
                f"{self.top_final} <= {self.top_rapido} <= {self.candidatos}"
            )

    @classmethod
    def do_ambiente(cls, arquivo_env: str | Path | None = None) -> ConfigBusca:
        """Monta a configuracao a partir das variaveis de ambiente.

        Variaveis lidas (todas opcionais): ``EMBEDDING_URL``,
        ``EMBEDDING_DIM``, ``RERANK_FAST_URL``, ``RERANK_DENSE_URL``,
        ``BUSCA_CANDIDATOS``, ``BUSCA_TOP_RAPIDO``, ``BUSCA_TOP_FINAL``,
        ``BUSCA_RRF_K``, ``EMBEDDING_INSTRUCAO``, ``RERANK_TIMEOUT_S`` e
        ``BUSCA_USAR_DENSO`` (``true``/``false``).

        Parameters
        ----------
        arquivo_env : str or Path or None, optional
            Caminho do arquivo ``.env``. ``None`` usa o ``.env`` da raiz.

        Returns
        -------
        ConfigBusca
            Configuracao validada.

        Raises
        ------
        ValueError
            Se algum valor for invalido (ver :meth:`__post_init__`) ou se
            ``BUSCA_USAR_DENSO`` nao for um booleano reconhecido.
        """
        load_dotenv(arquivo_env or RAIZ_PROJETO / ".env")
        p = cls()
        e = os.getenv
        return cls(
            embedding_url=e("EMBEDDING_URL", p.embedding_url).rstrip("/"),
            embedding_dim=int(e("EMBEDDING_DIM", p.embedding_dim)),
            rerank_rapido_url=e("RERANK_FAST_URL", p.rerank_rapido_url).rstrip("/"),
            rerank_denso_url=e("RERANK_DENSE_URL", p.rerank_denso_url).rstrip("/"),
            candidatos=int(e("BUSCA_CANDIDATOS", p.candidatos)),
            top_rapido=int(e("BUSCA_TOP_RAPIDO", p.top_rapido)),
            top_final=int(e("BUSCA_TOP_FINAL", p.top_final)),
            rrf_k=int(e("BUSCA_RRF_K", p.rrf_k)),
            instrucao_consulta=e("EMBEDDING_INSTRUCAO", p.instrucao_consulta),
            timeout_rerank_s=float(e("RERANK_TIMEOUT_S", p.timeout_rerank_s)),
            usar_rerank_denso=ler_booleano(e("BUSCA_USAR_DENSO"), p.usar_rerank_denso),
        )


def ler_booleano(valor: str | None, padrao: bool) -> bool:
    """Converta o texto de uma variavel de ambiente em booleano.

    Parameters
    ----------
    valor : str or None
        Texto lido do ambiente. ``None`` ou vazio usa ``padrao``.
    padrao : bool
        Valor usado quando a variavel nao esta definida.

    Returns
    -------
    bool
        ``True`` para ``1/true/sim/yes/on`` e ``False`` para
        ``0/false/nao/no/off`` (sem diferenciar maiusculas).

    Raises
    ------
    ValueError
        Se o texto nao for nenhum dos valores reconhecidos.
    """
    if valor is None or not valor.strip():
        return padrao
    texto = valor.strip().lower()
    if texto in {"1", "true", "sim", "yes", "on"}:
        return True
    if texto in {"0", "false", "nao", "não", "no", "off"}:
        return False
    raise ValueError(f"Valor booleano invalido: {valor!r}")
