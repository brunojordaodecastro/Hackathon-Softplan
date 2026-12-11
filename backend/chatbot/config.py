"""Configuracao do chatbot."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

from dados.conexao import RAIZ_PROJETO

MODELO_PADRAO = "hf.co/allenai/OLMoE-1B-7B-0125-Instruct-GGUF:Q4_K_M"
"""Nome do OLMoE-1B-7B-0125-Instruct (Q4_K_M) no Ollama."""


@dataclass(frozen=True)
class ConfigChat:
    """Parametros do modelo de chat e da montagem do prompt.

    Attributes
    ----------
    ollama_url : str
        URL base do Ollama.
    modelo : str
        Modelo de chat padrao no Ollama.
    num_ctx : int
        Janela de contexto, em tokens, pedida ao Ollama. O OLMoE foi
        treinado com 4096; valores maiores nao ajudam.
    max_tokens_resposta : int
        Limite de tokens gerados por resposta (``num_predict``).
    temperatura : float
        Temperatura de amostragem. Valores baixos deixam o modelo mais
        fiel aos trechos.
    chars_por_token : float
        Estimativa conservadora de caracteres por token do OLMoE em
        portugues (medido: 2,9). Usada para caber o contexto em
        ``num_ctx`` sem truncamento pelo Ollama.
    max_turnos_historico : int
        Quantos pares pergunta/resposta anteriores entram no prompt.
    timeout_s : float
        Timeout, em segundos, de cada chamada ao Ollama.
    """

    ollama_url: str = "http://127.0.0.1:11434"
    modelo: str = MODELO_PADRAO
    num_ctx: int = 4096
    max_tokens_resposta: int = 512
    temperatura: float = 0.2
    chars_por_token: float = 2.5
    max_turnos_historico: int = 3
    timeout_s: float = 600.0

    def __post_init__(self) -> None:
        """Valida os limites.

        Returns
        -------
        None

        Raises
        ------
        ValueError
            Se algum valor estiver fora do intervalo aceito ou se
            ``max_tokens_resposta`` deixar menos de 1024 tokens para o prompt.
        """
        if self.max_tokens_resposta < 1:
            raise ValueError("max_tokens_resposta deve ser >= 1")
        if self.num_ctx - self.max_tokens_resposta < 1024:
            raise ValueError("num_ctx deve deixar pelo menos 1024 tokens para o prompt")
        if not 0.0 <= self.temperatura <= 2.0:
            raise ValueError("temperatura deve estar entre 0 e 2")
        if self.chars_por_token <= 0:
            raise ValueError("chars_por_token deve ser > 0")
        if self.max_turnos_historico < 0:
            raise ValueError("max_turnos_historico deve ser >= 0")

    @classmethod
    def do_ambiente(cls, arquivo_env: str | Path | None = None) -> ConfigChat:
        """Monta a configuracao a partir das variaveis de ambiente.

        Variaveis lidas (todas opcionais): ``OLLAMA_URL``, ``CHAT_MODEL``,
        ``CHAT_NUM_CTX``, ``CHAT_MAX_TOKENS``, ``CHAT_TEMPERATURA``,
        ``CHAT_CHARS_POR_TOKEN``, ``CHAT_HISTORICO_TURNOS`` e
        ``CHAT_TIMEOUT_S``.

        Parameters
        ----------
        arquivo_env : str or Path or None, optional
            Caminho do arquivo ``.env``. ``None`` usa o ``.env`` da raiz.

        Returns
        -------
        ConfigChat
            Configuracao validada.

        Raises
        ------
        ValueError
            Se algum valor for invalido.
        """
        load_dotenv(arquivo_env or RAIZ_PROJETO / ".env")
        p = cls()
        e = os.getenv
        return cls(
            ollama_url=e("OLLAMA_URL", p.ollama_url).rstrip("/"),
            modelo=e("CHAT_MODEL", p.modelo),
            num_ctx=int(e("CHAT_NUM_CTX", p.num_ctx)),
            max_tokens_resposta=int(e("CHAT_MAX_TOKENS", p.max_tokens_resposta)),
            temperatura=float(e("CHAT_TEMPERATURA", p.temperatura)),
            chars_por_token=float(e("CHAT_CHARS_POR_TOKEN", p.chars_por_token)),
            max_turnos_historico=int(e("CHAT_HISTORICO_TURNOS", p.max_turnos_historico)),
            timeout_s=float(e("CHAT_TIMEOUT_S", p.timeout_s)),
        )
