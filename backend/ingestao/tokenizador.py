"""Tokenizacao usando o endpoint ``/tokenize`` do ``llama-server``."""

from __future__ import annotations

import httpx


class ErroTokenizacao(RuntimeError):
    """Falha ao tokenizar o texto ou resposta inconsistente do servidor."""


class TokenizadorLlama:
    """Tokeniza textos com o tokenizador do modelo carregado no ``llama-server``.

    Usar o servidor do modelo de embedding garante que "1024 tokens" seja
    medido exatamente como o modelo mede.

    Parameters
    ----------
    url : str
        URL base do ``llama-server``, por exemplo ``"http://127.0.0.1:8084"``.
    cliente : httpx.Client or None, optional
        Cliente HTTP a reutilizar. ``None`` cria um cliente proprio.
    timeout_s : float, optional
        Timeout das requisicoes, em segundos. Ignorado se ``cliente`` for
        informado.
    """

    def __init__(
        self, url: str, cliente: httpx.Client | None = None, timeout_s: float = 300.0
    ) -> None:
        self._url = url.rstrip("/")
        self._cliente = cliente or httpx.Client(timeout=timeout_s)

    def comprimentos_em_bytes(self, texto: str) -> list[int]:
        """Tokeniza o texto e informa quantos bytes UTF-8 cada token ocupa.

        Pede ao servidor os ``pieces`` (texto de cada token). Um piece vem
        como ``str`` quando e UTF-8 valido ou como lista de bytes quando o
        token e um pedaco de um caractere multibyte (por exemplo, parte de
        um emoji). A soma dos comprimentos e conferida contra o texto
        original, entao os valores podem ser usados como offsets de corte.

        Parameters
        ----------
        texto : str
            Texto a tokenizar. Nenhum token especial e adicionado.

        Returns
        -------
        list of int
            Comprimento, em bytes UTF-8, de cada token, na ordem do texto.
            ``len(resultado)`` e o numero de tokens.

        Raises
        ------
        ErroTokenizacao
            Se o servidor responder com erro, se a resposta vier em formato
            inesperado ou se os pieces nao reconstruirem o texto original.
        """
        if not texto:
            return []
        try:
            resposta = self._cliente.post(
                f"{self._url}/tokenize",
                json={"content": texto, "add_special": False, "with_pieces": True},
            )
            resposta.raise_for_status()
            tokens = resposta.json()["tokens"]
        except (httpx.HTTPError, KeyError, ValueError) as erro:
            raise ErroTokenizacao(f"Falha ao tokenizar em {self._url}: {erro}") from erro

        comprimentos = [len(_piece_em_bytes(t)) for t in tokens]
        esperado = len(texto.encode("utf-8"))
        if sum(comprimentos) != esperado:
            raise ErroTokenizacao(
                f"Os tokens somam {sum(comprimentos)} bytes, mas o texto tem {esperado}. "
                "O tokenizador alterou o texto (normalizacao), entao os cortes nao seriam exatos."
            )
        return comprimentos

    def contar(self, texto: str) -> int:
        """Conta os tokens de um texto.

        Parameters
        ----------
        texto : str
            Texto a tokenizar.

        Returns
        -------
        int
            Numero de tokens, sem tokens especiais.
        """
        return len(self.comprimentos_em_bytes(texto))


def _piece_em_bytes(token: dict) -> bytes:
    """Converta o ``piece`` de um token do ``llama-server`` em bytes.

    Parameters
    ----------
    token : dict
        Item da lista ``tokens`` com as chaves ``id`` e ``piece``.

    Returns
    -------
    bytes
        Bytes UTF-8 que o token representa.

    Raises
    ------
    ErroTokenizacao
        Se o token nao tiver ``piece`` ou se ele nao for ``str`` nem lista
        de inteiros.
    """
    piece = token.get("piece") if isinstance(token, dict) else None
    if isinstance(piece, str):
        return piece.encode("utf-8")
    if isinstance(piece, list):
        return bytes(piece)
    raise ErroTokenizacao(f"Token sem 'piece' valido: {token!r}")
