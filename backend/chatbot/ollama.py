"""Cliente da API de chat do Ollama."""

from __future__ import annotations

import time
from collections.abc import Sequence
from dataclasses import dataclass

import httpx


class ErroChat(RuntimeError):
    """Falha ao gerar a resposta no Ollama."""


@dataclass(frozen=True)
class RespostaChat:
    """Resposta gerada pelo modelo de chat.

    Attributes
    ----------
    texto : str
        Conteudo da resposta, sem espacos nas pontas.
    modelo : str
        Modelo que gerou a resposta.
    tokens_prompt : int
        Tokens do prompt processados (``prompt_eval_count``). Pode ser
        menor que o prompt real quando o Ollama reaproveita cache.
    tokens_resposta : int
        Tokens gerados (``eval_count``).
    motivo_fim : str
        ``"stop"`` quando o modelo terminou; ``"length"`` quando bateu no
        limite de tokens.
    duracao_s : float
        Tempo da chamada, em segundos.
    """

    texto: str
    modelo: str
    tokens_prompt: int
    tokens_resposta: int
    motivo_fim: str
    duracao_s: float


class ClienteOllama:
    """Conversa com um modelo de chat servido pelo Ollama.

    Parameters
    ----------
    url : str
        URL base do Ollama, por exemplo ``"http://127.0.0.1:11434"``.
    modelo : str
        Modelo padrao usado quando :meth:`conversar` nao recebe outro.
    cliente : httpx.Client or None, optional
        Cliente HTTP a reutilizar. ``None`` cria um cliente proprio.
    timeout_s : float, optional
        Timeout das chamadas, em segundos. Ignorado se ``cliente`` for
        informado.
    """

    def __init__(
        self,
        url: str,
        modelo: str,
        cliente: httpx.Client | None = None,
        timeout_s: float = 600.0,
    ) -> None:
        self._url = url.rstrip("/")
        self.modelo = modelo
        self._cliente = cliente or httpx.Client(timeout=timeout_s)

    def online(self, timeout_s: float = 3.0) -> bool:
        """Verifica se o Ollama esta no ar.

        Parameters
        ----------
        timeout_s : float, optional
            Tempo maximo de espera, em segundos.

        Returns
        -------
        bool
            ``True`` se ``GET /api/version`` responder 200.
        """
        try:
            resposta = self._cliente.get(f"{self._url}/api/version", timeout=timeout_s)
            return resposta.status_code == 200
        except httpx.HTTPError:
            return False

    def modelos(self) -> list[str]:
        """Lista os modelos instalados no Ollama.

        Returns
        -------
        list of str
            Nomes dos modelos (``/api/tags``), na ordem do Ollama.

        Raises
        ------
        ErroChat
            Se o Ollama nao responder ou a resposta vier em formato inesperado.
        """
        try:
            resposta = self._cliente.get(f"{self._url}/api/tags", timeout=10)
            resposta.raise_for_status()
            return [m["name"] for m in resposta.json()["models"]]
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as erro:
            raise ErroChat(f"Falha ao listar modelos do Ollama ({self._url}): {erro}") from erro

    def conversar(
        self,
        mensagens: Sequence[dict[str, str]],
        num_ctx: int,
        max_tokens: int,
        temperatura: float,
        modelo: str | None = None,
    ) -> RespostaChat:
        """Envia a conversa ao modelo e devolve a resposta completa (sem streaming).

        Parameters
        ----------
        mensagens : Sequence of dict
            Mensagens no formato ``{"role": ..., "content": ...}``, com
            ``role`` em ``system``, ``user`` ou ``assistant``.
        num_ctx : int
            Janela de contexto, em tokens.
        max_tokens : int
            Maximo de tokens a gerar.
        temperatura : float
            Temperatura de amostragem.
        modelo : str or None, optional
            Modelo a usar. ``None`` usa o padrao do cliente.

        Returns
        -------
        RespostaChat
            Texto gerado e metricas da chamada.

        Raises
        ------
        ValueError
            Se ``mensagens`` estiver vazia.
        ErroChat
            Se o Ollama falhar, o modelo nao existir ou a resposta vier vazia.
        """
        if not mensagens:
            raise ValueError("mensagens vazia")
        nome = modelo or self.modelo
        corpo = {
            "model": nome,
            "messages": list(mensagens),
            "stream": False,
            "keep_alive": "30m",
            "options": {"num_ctx": num_ctx, "num_predict": max_tokens, "temperature": temperatura},
        }
        inicio = time.perf_counter()
        try:
            resposta = self._cliente.post(f"{self._url}/api/chat", json=corpo)
            resposta.raise_for_status()
            dados = resposta.json()
            texto = dados["message"]["content"].strip()
        except httpx.HTTPStatusError as erro:
            detalhe = erro.response.text[:300]
            codigo = erro.response.status_code
            raise ErroChat(f"Ollama recusou o pedido ({codigo}): {detalhe}") from erro
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as erro:
            raise ErroChat(f"Falha ao conversar com o Ollama ({self._url}): {erro}") from erro
        if not texto:
            raise ErroChat(f"O modelo {nome} devolveu uma resposta vazia")
        return RespostaChat(
            texto=texto,
            modelo=nome,
            tokens_prompt=int(dados.get("prompt_eval_count") or 0),
            tokens_resposta=int(dados.get("eval_count") or 0),
            motivo_fim=str(dados.get("done_reason") or ""),
            duracao_s=time.perf_counter() - inicio,
        )
