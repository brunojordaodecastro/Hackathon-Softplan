"""Agente de chat RAG: busca os trechos, monta o prompt e garante a resposta em portugues.

Fluxo de :meth:`AgenteChat.responder`::

    pergunta -> ServicoBusca (Neo4j + rerank) -> ate 10 chunks ordenados
             -> cabem no contexto do OLMoE (4096 tokens) -> prompt em portugues
             -> Ollama -> resposta
             -> se nao parecer portugues: refaz uma vez com instrucao mais forte
"""

from __future__ import annotations

import logging
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Protocol

from backend.busca.servico import ResultadoBusca
from backend.chatbot.config import ConfigChat
from backend.chatbot.historico import HistoricoSessoes
from backend.chatbot.idioma import parece_portugues
from backend.chatbot.ollama import RespostaChat
from backend.chatbot.prompts import (
    TrechoContexto,
    calcular_orcamento_chars,
    montar_contexto,
    montar_mensagens,
)

log = logging.getLogger(__name__)


class Busca(Protocol):
    """Interface minima do servico de busca usada pelo agente."""

    def buscar(self, pergunta: str) -> ResultadoBusca:
        """Chunks mais relevantes para a pergunta."""
        ...

    def status_servicos(self) -> dict[str, bool]:
        """Estado dos modelos usados na busca."""
        ...


class ModeloChat(Protocol):
    """Interface minima do cliente de chat usada pelo agente."""

    modelo: str

    def online(self) -> bool:
        """Indica se o servidor de chat esta no ar."""
        ...

    def conversar(
        self,
        mensagens: Sequence[dict[str, str]],
        num_ctx: int,
        max_tokens: int,
        temperatura: float,
        modelo: str | None = None,
    ) -> RespostaChat:
        """Gera a resposta para a conversa."""
        ...


@dataclass
class RespostaAgente:
    """Resposta do agente para uma pergunta.

    Attributes
    ----------
    resposta : str
        Texto da resposta, em portugues.
    contexto : list of TrechoContexto
        Trechos que entraram no prompt, na ordem de relevancia.
    n_recuperados : int
        Chunks entregues pela busca (antes do corte pelo tamanho do contexto).
    modelo : str
        Modelo que gerou a resposta.
    refeita_em_portugues : bool
        ``True`` se a primeira resposta nao veio em portugues e foi refeita.
    tokens_prompt : int
        Tokens do prompt informados pelo Ollama.
    tokens_resposta : int
        Tokens gerados.
    avisos : list of str
        Problemas que nao impediram a resposta (servico fora, busca degradada,
        idioma, contexto no limite).
    tempos_s : dict of str to float
        Duracao das etapas (``busca``, ``chat`` e as etapas internas da busca).
    """

    resposta: str
    contexto: list[TrechoContexto]
    n_recuperados: int
    modelo: str
    refeita_em_portugues: bool = False
    tokens_prompt: int = 0
    tokens_resposta: int = 0
    avisos: list[str] = field(default_factory=list)
    tempos_s: dict[str, float] = field(default_factory=dict)


class AgenteChat:
    """Responde perguntas com base nos documentos do Neo4j, sempre em portugues.

    Parameters
    ----------
    busca : Busca
        Normalmente um :class:`~backend.busca.servico.ServicoBusca`.
    chat : ModeloChat
        Normalmente um :class:`~backend.chatbot.ollama.ClienteOllama`.
    config : ConfigChat or None, optional
        Limites do modelo e do prompt. ``None`` usa os padroes.
    historico : HistoricoSessoes or None, optional
        Memoria das conversas. ``None`` cria uma com
        ``config.max_turnos_historico`` turnos.
    """

    def __init__(
        self,
        busca: Busca,
        chat: ModeloChat,
        config: ConfigChat | None = None,
        historico: HistoricoSessoes | None = None,
    ) -> None:
        self._busca = busca
        self._chat = chat
        self.config = config or ConfigChat()
        self.historico = historico or HistoricoSessoes(self.config.max_turnos_historico)

    def status_servicos(self) -> dict[str, bool]:
        """Verifica os modelos usados pelo agente.

        Returns
        -------
        dict of str to bool
            Estado dos servicos da busca mais ``"chat"`` (Ollama).
        """
        return {**self._busca.status_servicos(), "chat": self._chat.online()}

    def responder(
        self, pergunta: str, sessao: str = "padrao", modelo: str | None = None
    ) -> RespostaAgente:
        """Responde uma pergunta usando os trechos mais relevantes dos documentos.

        Se a busca falhar, o modelo responde sem trechos e o motivo vai para
        ``avisos``. Se a resposta nao parecer portugues, ela e refeita uma
        vez com temperatura 0 e instrucao de idioma reforcada.

        Parameters
        ----------
        pergunta : str
            Pergunta do usuario.
        sessao : str, optional
            Identificador da conversa, para o historico.
        modelo : str or None, optional
            Modelo de chat. ``None`` usa o padrao do cliente.

        Returns
        -------
        RespostaAgente
            Resposta, trechos usados, metricas e avisos.

        Raises
        ------
        ValueError
            Se a pergunta for vazia.
        ErroChat
            Se o Ollama falhar (sem modelo de chat nao ha resposta).
        """
        pergunta = pergunta.strip()
        if not pergunta:
            raise ValueError("pergunta vazia")
        avisos: list[str] = []
        tempos: dict[str, float] = {}

        inicio = time.perf_counter()
        try:
            resultado = self._busca.buscar(pergunta)
            chunks = resultado.chunks
            avisos.extend(resultado.avisos)
            tempos.update({f"busca_{k}": v for k, v in resultado.tempos_s.items()})
        except Exception as erro:  # noqa: BLE001 - responde sem trechos
            log.warning("Busca falhou: %s", erro)
            chunks = []
            avisos.append(
                f"A busca nos documentos falhou ({type(erro).__name__}); resposta sem trechos."
            )
        tempos["busca"] = time.perf_counter() - inicio

        historico = self.historico.obter(sessao)
        orcamento = calcular_orcamento_chars(self.config, pergunta, historico)
        contexto, trechos = montar_contexto(chunks, orcamento)

        inicio = time.perf_counter()
        resposta = self._gerar(montar_mensagens(pergunta, contexto, historico), modelo, None)
        refeita = False
        if not parece_portugues(resposta.texto):
            log.info("Resposta fora do portugues; refazendo: %r", resposta.texto[:80])
            refeita = True
            mensagens = montar_mensagens(pergunta, contexto, historico, reforco=True)
            resposta = self._gerar(mensagens, modelo, 0.0)
            if not parece_portugues(resposta.texto):
                avisos.append("O modelo nao respondeu em portugues mesmo apos nova tentativa.")
        tempos["chat"] = time.perf_counter() - inicio

        if resposta.tokens_prompt + resposta.tokens_resposta >= self.config.num_ctx:
            avisos.append("O prompt chegou ao limite de contexto do modelo; pode ter sido cortado.")
        self.historico.adicionar(sessao, pergunta, resposta.texto)
        return RespostaAgente(
            resposta=resposta.texto,
            contexto=trechos,
            n_recuperados=len(chunks),
            modelo=resposta.modelo,
            refeita_em_portugues=refeita,
            tokens_prompt=resposta.tokens_prompt,
            tokens_resposta=resposta.tokens_resposta,
            avisos=avisos,
            tempos_s=tempos,
        )

    def _gerar(
        self, mensagens: list[dict[str, str]], modelo: str | None, temperatura: float | None
    ) -> RespostaChat:
        """Chama o modelo de chat com os limites da configuracao.

        Parameters
        ----------
        mensagens : list of dict
            Conversa completa.
        modelo : str or None
            Modelo a usar; ``None`` usa o padrao.
        temperatura : float or None
            Temperatura; ``None`` usa ``config.temperatura``.

        Returns
        -------
        RespostaChat
            Resposta do modelo.
        """
        return self._chat.conversar(
            mensagens,
            num_ctx=self.config.num_ctx,
            max_tokens=self.config.max_tokens_resposta,
            temperatura=self.config.temperatura if temperatura is None else temperatura,
            modelo=modelo,
        )
