"""Assistente de revisao com o Ollama local.

O assistente so explica pendencias ja detectadas pelas regras e responde
perguntas sobre o imovel selecionado. Ele recebe apenas os campos necessarios,
a regra e a evidencia, e nunca altera o registro: a correcao depende da
confirmacao do servidor na interface.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import httpx
from dotenv import load_dotenv

from backend.sinter.regras import CAMPOS, Pendencia
from dados.conexao import RAIZ_PROJETO

_INSTRUCOES_EXPLICACAO = (
    "Você é o assistente de revisão cadastral de um piloto local do Sinter. "
    "Explique ao servidor municipal, em português do Brasil e em até três frases, a pendência "
    "que a validação já detectou e por que a regra existe. Depois liste de uma a três ações "
    "possíveis, curtas e práticas. Use somente os dados enviados. Não invente CEPs, áreas, "
    "nomes ou códigos. Quando a correção depender de um dado que não está nos dados enviados, "
    "oriente a conferência na fonte municipal (cadastro imobiliário). Você não altera o "
    "registro; só o servidor confirma a correção."
)

_INSTRUCOES_PERGUNTA = (
    "Você é o assistente de revisão cadastral de um piloto local do Sinter. Responda, em "
    "português do Brasil e em até quatro frases, à pergunta do servidor sobre o imóvel descrito "
    "nos dados enviados. Use somente esses dados, as pendências detectadas e as regras citadas. "
    "Não invente valores. Se a resposta depender de algo que não está nos dados, diga isso e "
    "oriente a conferência na fonte municipal. Você não altera o registro; só o servidor "
    "confirma correções."
)

_ESQUEMA_EXPLICACAO = {
    "type": "object",
    "properties": {
        "explicacao": {"type": "string"},
        "acoes": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["explicacao", "acoes"],
}

_RELACIONADOS: dict[str, tuple[str, ...]] = {
    "cep": ("tipoLogradouro", "nomeLogradouro", "bairro"),
    "bairro": ("temBairro", "nomeLogradouro"),
    "temBairro": ("bairro",),
    "areaConstruida": ("tipoImovel", "tpArquitetonico", "destinacaoImovel"),
    "tpArquitetonico": ("tipoImovel", "areaConstruida", "destinacaoImovel"),
    "destinacaoImovel": ("tipoImovel", "areaConstruida", "tpArquitetonico"),
    "geometria": ("geolot",),
    "geolot": (),
}
"""Campos enviados ao modelo junto com cada campo pendente."""

_NUMERO = re.compile(r"\d(?:[\d.\-/]*\d)?")
_RACIOCINIO = re.compile(r"<think>.*?</think>", re.S)


class ErroAssistente(RuntimeError):
    """Ollama indisponivel ou resposta inutilizavel."""


@dataclass(frozen=True)
class ConfigAssistente:
    """Endereco e modelo do Ollama.

    Attributes
    ----------
    url : str
        Endereco do Ollama, sem barra no final.
    modelo : str
        Modelo usado nas respostas, por exemplo ``"qwen2.5:3b"``.
    timeout_s : float
        Tempo maximo de espera por resposta, em segundos.
    """

    url: str = "http://127.0.0.1:11434"
    modelo: str = "qwen2.5:3b"
    timeout_s: float = 120.0

    @classmethod
    def do_ambiente(cls, arquivo_env: str | Path | None = None) -> ConfigAssistente:
        """Le ``OLLAMA_URL``, ``OLLAMA_MODEL`` e ``OLLAMA_TIMEOUT`` do ambiente.

        Parameters
        ----------
        arquivo_env : str or Path or None, optional
            Arquivo ``.env``. ``None`` usa o ``.env`` da raiz do projeto.

        Returns
        -------
        ConfigAssistente
            Configuracao com os valores padrao para o que nao estiver definido.
        """
        load_dotenv(arquivo_env or RAIZ_PROJETO / ".env")
        return cls(
            url=os.getenv("OLLAMA_URL", cls.url).rstrip("/"),
            modelo=os.getenv("OLLAMA_MODEL", cls.modelo),
            timeout_s=float(os.getenv("OLLAMA_TIMEOUT", str(cls.timeout_s))),
        )


@dataclass(frozen=True)
class Explicacao:
    """Explicacao de uma pendencia gerada pelo assistente.

    Attributes
    ----------
    explicacao : str
        Texto para o servidor.
    acoes : list of str
        Acoes possiveis, na ordem sugerida.
    """

    explicacao: str
    acoes: list[str]


class ClienteOllama:
    """Cliente da API nativa do Ollama (``/api/chat`` e ``/api/tags``).

    Parameters
    ----------
    config : ConfigAssistente
        Endereco, modelo e timeout.
    transporte : httpx.BaseTransport or None, optional
        Transporte HTTP alternativo, usado nos testes.
    """

    def __init__(
        self, config: ConfigAssistente, transporte: httpx.BaseTransport | None = None
    ) -> None:
        self.config = config
        self._http = httpx.Client(
            base_url=config.url, timeout=config.timeout_s, transport=transporte
        )

    @property
    def modelo(self) -> str:
        """Modelo configurado."""
        return self.config.modelo

    def status(self) -> dict[str, object]:
        """Confere se o Ollama responde e se o modelo configurado esta instalado.

        Returns
        -------
        dict
            ``disponivel`` (bool), ``modelo`` (str) e ``detalhe`` (str).
        """
        try:
            resposta = self._http.get("/api/tags", timeout=3.0)
            resposta.raise_for_status()
            modelos = resposta.json().get("models", [])
        except (httpx.HTTPError, ValueError, AttributeError):
            return {
                "disponivel": False,
                "modelo": self.modelo,
                "detalhe": f"o Ollama não respondeu em {self.config.url}",
            }
        nomes = {
            m.get(chave) for m in modelos if isinstance(m, dict) for chave in ("name", "model")
        }
        if self.modelo not in nomes and f"{self.modelo}:latest" not in nomes:
            return {
                "disponivel": False,
                "modelo": self.modelo,
                "detalhe": f"o modelo {self.modelo} não está instalado (ollama pull {self.modelo})",
            }
        return {"disponivel": True, "modelo": self.modelo, "detalhe": "Ollama local"}

    def conversar(
        self, mensagens: Sequence[Mapping[str, str]], formato: Mapping[str, object] | None = None
    ) -> str:
        """Envia uma conversa ao modelo e devolve o texto da resposta.

        Parameters
        ----------
        mensagens : Sequence of Mapping
            Mensagens com ``role`` e ``content``.
        formato : Mapping or None, optional
            Esquema JSON para resposta estruturada.

        Returns
        -------
        str
            Conteudo da resposta, sem blocos de raciocinio.

        Raises
        ------
        ErroAssistente
            Se o Ollama nao responder ou devolver algo fora do formato.
        """
        corpo: dict[str, object] = {
            "model": self.modelo,
            "messages": [dict(m) for m in mensagens],
            "stream": False,
            "options": {"temperature": 0.2},
        }
        if formato is not None:
            corpo["format"] = dict(formato)
        try:
            resposta = self._http.post("/api/chat", json=corpo)
            resposta.raise_for_status()
            conteudo = resposta.json()["message"]["content"]
        except httpx.HTTPStatusError as erro:
            raise ErroAssistente(
                f"o Ollama recusou o pedido ({erro.response.status_code}): "
                f"{erro.response.text[:200]}"
            ) from erro
        except httpx.HTTPError as erro:
            raise ErroAssistente(f"o Ollama não respondeu em {self.config.url}") from erro
        except (KeyError, TypeError, ValueError) as erro:
            raise ErroAssistente("a resposta do Ollama veio fora do formato esperado") from erro
        if not isinstance(conteudo, str):
            raise ErroAssistente("a resposta do Ollama veio fora do formato esperado")
        return _RACIOCINIO.sub("", conteudo).strip()


def remover_valores_sem_fonte(texto: str, fonte: str) -> str:
    """Tira as frases que citam numeros longos ausentes dos dados enviados.

    Protege contra valores inventados pelo modelo, como um CEP ou uma area
    que nao estavam no contexto. Numeros com menos de cinco digitos (codigos,
    contagens) sao mantidos.

    Parameters
    ----------
    texto : str
        Resposta do modelo.
    fonte : str
        Tudo o que foi enviado ao modelo.

    Returns
    -------
    str
        Texto sem as frases com valores sem fonte.
    """
    conhecidos = {re.sub(r"\D", "", m) for m in _NUMERO.findall(fonte)}

    def tem_fonte(frase: str) -> bool:
        numeros = (re.sub(r"\D", "", m) for m in _NUMERO.findall(frase))
        return all(n in conhecidos for n in numeros if len(n) >= 5)

    frases = re.split(r"(?<=[.!?])\s+", texto.strip())
    return " ".join(f for f in frases if f and tem_fonte(f)).strip()


def explicar(
    cliente: ClienteOllama, valores: Mapping[str, str | None], pendencia: Pendencia
) -> Explicacao:
    """Pede ao modelo uma explicacao da pendencia e acoes possiveis.

    Parameters
    ----------
    cliente : ClienteOllama
        Cliente do Ollama.
    valores : Mapping of str to (str or None)
        Valores atuais do registro. So os campos relacionados a pendencia
        sao enviados.
    pendencia : Pendencia
        Pendencia detectada pelas regras.

    Returns
    -------
    Explicacao
        Explicacao e acoes, sem valores que nao estavam nos dados enviados.

    Raises
    ------
    ErroAssistente
        Se o Ollama falhar ou a resposta nao for aproveitavel.
    """
    relacionados = _RELACIONADOS.get(pendencia.campo, ("tipoImovel",))
    contexto = {
        "regra": pendencia.codigo,
        "natureza": (
            "erro cadastral que bloqueia o preparo do envio"
            if pendencia.tipo == "cadastral"
            else "alerta do mapa local; não bloqueia o cadastro"
        ),
        "campo": CAMPOS[pendencia.campo].rotulo,
        "valor_atual": pendencia.valor if pendencia.valor is not None else "vazio",
        "mensagem_da_validacao": pendencia.mensagem,
        "orientacao_da_regra": pendencia.acao,
        "evidencia_disponivel": pendencia.evidencia or "nenhuma",
        "regra_oficial": pendencia.fonte,
        "campos_relacionados": {c: valores.get(c) for c in relacionados},
    }
    enviado = json.dumps(contexto, ensure_ascii=False)
    bruto = cliente.conversar(
        [
            {"role": "system", "content": _INSTRUCOES_EXPLICACAO},
            {"role": "user", "content": enviado},
        ],
        _ESQUEMA_EXPLICACAO,
    )
    try:
        dados = json.loads(bruto)
        explicacao = str(dados["explicacao"]).strip()
        acoes = [str(a).strip() for a in dados.get("acoes") or [] if str(a).strip()]
    except (ValueError, KeyError, TypeError, AttributeError) as erro:
        raise ErroAssistente("o assistente não devolveu uma explicação legível") from erro
    explicacao = remover_valores_sem_fonte(explicacao, enviado)
    if not explicacao:
        raise ErroAssistente("a resposta citou valores sem fonte e foi descartada")
    acoes = [a for a in (remover_valores_sem_fonte(a, enviado) for a in acoes[:3]) if a]
    return Explicacao(explicacao=explicacao, acoes=acoes)


def responder(
    cliente: ClienteOllama,
    valores: Mapping[str, str | None],
    pendencias: Sequence[Pendencia],
    pergunta: str,
) -> str:
    """Responde a uma pergunta livre sobre o imovel selecionado.

    Parameters
    ----------
    cliente : ClienteOllama
        Cliente do Ollama.
    valores : Mapping of str to (str or None)
        Valores atuais do registro (o codigo interno do cadastro nao e enviado).
    pendencias : Sequence of Pendencia
        Pendencias atuais do registro.
    pergunta : str
        Pergunta do servidor.

    Returns
    -------
    str
        Resposta sem valores que nao estavam nos dados enviados.

    Raises
    ------
    ErroAssistente
        Se o Ollama falhar ou a resposta nao for aproveitavel.
    """
    dados = {
        "imovel": {c: v for c, v in valores.items() if c in CAMPOS},
        "pendencias": [
            {
                "regra": p.codigo,
                "campo": CAMPOS[p.campo].rotulo,
                "valor_atual": p.valor if p.valor is not None else "vazio",
                "mensagem": p.mensagem,
                "orientacao": p.acao,
                "fonte": p.fonte,
            }
            for p in pendencias
        ]
        or "nenhuma: o imóvel passou nas regras testadas",
    }
    enviado = json.dumps(dados, ensure_ascii=False)
    bruto = cliente.conversar(
        [
            {"role": "system", "content": _INSTRUCOES_PERGUNTA},
            {"role": "user", "content": f"Dados do imóvel:\n{enviado}\n\nPergunta: {pergunta}"},
        ]
    )
    texto = remover_valores_sem_fonte(bruto, f"{enviado} {pergunta}")
    if not texto:
        raise ErroAssistente("a resposta citou valores sem fonte e foi descartada")
    return texto
