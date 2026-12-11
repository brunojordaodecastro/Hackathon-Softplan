"""Cliente do endpoint ``/v1/rerank`` do ``llama-server``."""
from __future__ import annotations

from collections.abc import Sequence

import httpx


class ErroRerank(RuntimeError):
    """Falha ao reranquear ou resposta inconsistente do servidor."""


class ClienteRerank:
    """Reordena documentos por relevancia com um modelo reranker (Qwen3-Reranker).

    O reranker le a pergunta e cada documento juntos e devolve uma nota de
    relevancia entre 0 e 1. E mais preciso que a busca vetorial, mas bem
    mais lento, por isso roda so sobre os candidatos ja recuperados.

    Parameters
    ----------
    url : str
        URL base do ``llama-server`` iniciado com ``--reranking``.
    nome : str
        Nome curto para mensagens e logs, por exemplo ``"rapido-0.6B"``.
    cliente : httpx.Client or None, optional
        Cliente HTTP a reutilizar. ``None`` cria um cliente proprio.
    timeout_s : float, optional
        Timeout de cada chamada, em segundos. Ignorado se ``cliente`` for
        informado.
    """

    def __init__(self, url: str, nome: str, cliente: httpx.Client | None = None,
                 timeout_s: float = 1800.0) -> None:
        self._url = url.rstrip("/")
        self.nome = nome
        self._cliente = cliente or httpx.Client(timeout=timeout_s)

    @property
    def url(self) -> str:
        """URL base do servidor."""
        return self._url

    def online(self, timeout_s: float = 3.0) -> bool:
        """Verifica se o servidor esta no ar e com o modelo carregado.

        Parameters
        ----------
        timeout_s : float, optional
            Tempo maximo de espera, em segundos.

        Returns
        -------
        bool
            ``True`` se ``GET /health`` responder 200. O ``llama-server``
            responde 503 enquanto ainda carrega o modelo.
        """
        try:
            return self._cliente.get(f"{self._url}/health", timeout=timeout_s).status_code == 200
        except httpx.HTTPError:
            return False

    def reranquear(self, pergunta: str, documentos: Sequence[str],
                   top_n: int | None = None) -> list[tuple[int, float]]:
        """Ordena documentos pela relevancia em relacao a pergunta.

        Parameters
        ----------
        pergunta : str
            Pergunta do usuario.
        documentos : Sequence of str
            Textos a avaliar (normalmente o texto dos chunks).
        top_n : int or None, optional
            Quantos dos melhores devolver. ``None`` devolve todos.

        Returns
        -------
        list of tuple (int, float)
            Pares ``(indice_em_documentos, nota)`` em ordem decrescente de
            nota, com no maximo ``top_n`` itens. Lista vazia se
            ``documentos`` for vazio.

        Raises
        ------
        ValueError
            Se ``pergunta`` for vazia ou ``top_n`` for menor que 1.
        ErroRerank
            Se o servidor falhar ou devolver indices invalidos ou repetidos.
        """
        if not pergunta.strip():
            raise ValueError("pergunta vazia")
        if top_n is not None and top_n < 1:
            raise ValueError("top_n deve ser >= 1")
        if not documentos:
            return []
        limite = len(documentos) if top_n is None else min(top_n, len(documentos))
        try:
            resposta = self._cliente.post(
                f"{self._url}/v1/rerank",
                json={"query": pergunta, "documents": list(documentos), "top_n": limite},
            )
            resposta.raise_for_status()
            itens = resposta.json()["results"]
            pares = [(int(i["index"]), float(i["relevance_score"])) for i in itens]
        except (httpx.HTTPError, KeyError, ValueError, TypeError) as erro:
            raise ErroRerank(f"Falha no reranker {self.nome} ({self._url}): {erro}") from erro

        indices = [i for i, _ in pares]
        if len(set(indices)) != len(indices) or any(not 0 <= i < len(documentos) for i in indices):
            raise ErroRerank(f"Reranker {self.nome} devolveu indices invalidos: {indices[:10]}")
        pares.sort(key=lambda par: par[1], reverse=True)
        return pares[:limite]
