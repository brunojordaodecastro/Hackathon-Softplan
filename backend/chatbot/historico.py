"""Historico de conversa em memoria, por sessao."""

from __future__ import annotations

import threading
from collections import OrderedDict, deque


class HistoricoSessoes:
    """Guarda os ultimos pares pergunta/resposta de cada sessao.

    O historico fica so na memoria do processo: some quando a API e
    reiniciada. As sessoes menos usadas sao descartadas quando o limite
    de sessoes e atingido. E seguro para uso por varias threads.

    Parameters
    ----------
    max_turnos : int, optional
        Pares guardados por sessao. 0 desliga o historico.
    max_sessoes : int, optional
        Sessoes mantidas ao mesmo tempo.
    max_chars_resposta : int, optional
        Respostas maiores sao cortadas antes de guardar, para nao ocupar o
        contexto do modelo.
    """

    def __init__(
        self, max_turnos: int = 3, max_sessoes: int = 1000, max_chars_resposta: int = 600
    ) -> None:
        if max_turnos < 0 or max_sessoes < 1 or max_chars_resposta < 1:
            raise ValueError("limites invalidos para o historico")
        self._max_turnos = max_turnos
        self._max_sessoes = max_sessoes
        self._max_chars = max_chars_resposta
        self._sessoes: OrderedDict[str, deque[tuple[str, str]]] = OrderedDict()
        self._trava = threading.Lock()

    def obter(self, sessao: str) -> list[tuple[str, str]]:
        """Devolve o historico de uma sessao.

        Parameters
        ----------
        sessao : str
            Identificador da sessao.

        Returns
        -------
        list of tuple (str, str)
            Pares ``(pergunta, resposta)``, do mais antigo ao mais recente.
            Lista vazia se a sessao nao existir.
        """
        with self._trava:
            turnos = self._sessoes.get(sessao)
            if turnos is None:
                return []
            self._sessoes.move_to_end(sessao)
            return list(turnos)

    def adicionar(self, sessao: str, pergunta: str, resposta: str) -> None:
        """Registra um par pergunta/resposta na sessao.

        Parameters
        ----------
        sessao : str
            Identificador da sessao.
        pergunta : str
            Pergunta do usuario.
        resposta : str
            Resposta do modelo; cortada em ``max_chars_resposta``.

        Returns
        -------
        None
        """
        if self._max_turnos == 0:
            return
        with self._trava:
            turnos = self._sessoes.get(sessao)
            if turnos is None:
                turnos = deque(maxlen=self._max_turnos)
                self._sessoes[sessao] = turnos
            turnos.append((pergunta, resposta[: self._max_chars]))
            self._sessoes.move_to_end(sessao)
            while len(self._sessoes) > self._max_sessoes:
                self._sessoes.popitem(last=False)

    def limpar(self, sessao: str) -> None:
        """Apaga o historico de uma sessao.

        Parameters
        ----------
        sessao : str
            Identificador da sessao.

        Returns
        -------
        None
        """
        with self._trava:
            self._sessoes.pop(sessao, None)
