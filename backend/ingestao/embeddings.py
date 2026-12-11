"""Cliente do endpoint ``/v1/embeddings`` do ``llama-server``."""

from __future__ import annotations

from collections.abc import Sequence

import httpx


class ErroEmbedding(RuntimeError):
    """Falha ao gerar embeddings ou resposta inconsistente do servidor."""


class ClienteEmbedding:
    """Gera vetores com o modelo de embedding servido pelo ``llama-server``.

    Os textos sao enviados em lotes. Cada resposta e conferida: precisa ter
    um vetor por texto, na ordem certa e com a dimensao esperada.

    Parameters
    ----------
    url : str
        URL base do ``llama-server``, por exemplo ``"http://127.0.0.1:8084"``.
    dimensao : int
        Dimensao esperada dos vetores (4096 para o Qwen3-Embedding-8B).
    tamanho_lote : int, optional
        Textos por requisicao. O servidor tem 4 slots de 2048 tokens; com
        chunks de 1024 tokens, lotes de ate 4 sao processados em paralelo.
    cliente : httpx.Client or None, optional
        Cliente HTTP a reutilizar. ``None`` cria um cliente proprio.
    timeout_s : float, optional
        Timeout das requisicoes, em segundos. Ignorado se ``cliente`` for
        informado.
    """

    def __init__(
        self,
        url: str,
        dimensao: int,
        tamanho_lote: int = 4,
        cliente: httpx.Client | None = None,
        timeout_s: float = 300.0,
    ) -> None:
        if tamanho_lote < 1:
            raise ValueError("tamanho_lote deve ser >= 1")
        self._url = url.rstrip("/")
        self.dimensao = dimensao
        self._tamanho_lote = tamanho_lote
        self._cliente = cliente or httpx.Client(timeout=timeout_s)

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

    def gerar(self, textos: Sequence[str]) -> list[list[float]]:
        """Gera um vetor para cada texto.

        Parameters
        ----------
        textos : Sequence of str
            Textos a vetorizar. Nenhum pode ser vazio.

        Returns
        -------
        list of list of float
            Um vetor de tamanho ``dimensao`` por texto, na mesma ordem de
            ``textos``. Lista vazia se ``textos`` for vazio.

        Raises
        ------
        ValueError
            Se algum texto for vazio ou so espacos.
        ErroEmbedding
            Se o servidor falhar ou devolver quantidade, ordem ou dimensao
            diferentes do esperado.
        """
        if any(not t.strip() for t in textos):
            raise ValueError("Textos vazios nao podem ser vetorizados")
        vetores: list[list[float]] = []
        for inicio in range(0, len(textos), self._tamanho_lote):
            vetores.extend(self._gerar_lote(list(textos[inicio : inicio + self._tamanho_lote])))
        return vetores

    def _gerar_lote(self, lote: list[str]) -> list[list[float]]:
        """Envia um lote ao servidor e valida a resposta.

        Parameters
        ----------
        lote : list of str
            Textos do lote.

        Returns
        -------
        list of list of float
            Vetores do lote, na ordem dos textos.

        Raises
        ------
        ErroEmbedding
            Se a requisicao falhar ou a resposta for inconsistente.
        """
        try:
            resposta = self._cliente.post(f"{self._url}/v1/embeddings", json={"input": lote})
            resposta.raise_for_status()
            dados = resposta.json()["data"]
        except (httpx.HTTPError, KeyError, ValueError) as erro:
            raise ErroEmbedding(f"Falha ao gerar embeddings em {self._url}: {erro}") from erro

        if len(dados) != len(lote):
            raise ErroEmbedding(f"Esperava {len(lote)} vetores, recebi {len(dados)}")
        dados = sorted(dados, key=lambda item: item["index"])
        if [item["index"] for item in dados] != list(range(len(lote))):
            raise ErroEmbedding("Indices da resposta nao correspondem aos textos enviados")
        vetores = [item["embedding"] for item in dados]
        for vetor in vetores:
            if len(vetor) != self.dimensao:
                raise ErroEmbedding(
                    f"Vetor com dimensao {len(vetor)}, esperado {self.dimensao}. "
                    "Confira EMBEDDING_DIM e o modelo carregado no servidor."
                )
        return vetores
