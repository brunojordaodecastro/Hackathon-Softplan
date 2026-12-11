"""Explicação da pendência por LLM, com a resposta validada em código.

A LLM só explica: a decisão de passar ou não é da regra. Toda resposta passa por
``validar_explicacao``; se falhar (ou a LLM estiver fora do ar), ``explicar_seguro`` devolve o
texto fixo do regras_sinter_v1_12.json. Este módulo não depende de rede para validar (o httpx só
é importado na chamada), então os testes rodam sem servidor de modelo.

Configuração da chamada, por variável de ambiente (as do chatbot, em ``.env.example``):

* ``OLLAMA_URL``, ``CHAT_MODEL``, ``CHAT_NUM_CTX`` e ``CHAT_MAX_TOKENS``: mesmo servidor e modelo
  do chatbot (Ollama, ``/api/chat``). É o padrão.
* ``LLM_API=openai`` troca para um servidor compatível com a API da OpenAI (llama.cpp,
  ``/v1/chat/completions``).
* ``LLM_BASE_URL``, ``LLM_MODEL`` e ``LLM_TIMEOUT_S`` sobrescrevem a URL, o modelo e o timeout.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable
from typing import Any

SISTEMA = (
    "Você explica pendências de cadastro imobiliário antes do envio ao Sinter"
    " (Receita Federal).\n"
    "Recebe UMA pendência já detectada por regra. Não decida se o registro está certo ou"
    " errado: isso já foi decidido.\n"
    "Responda em JSON com:\n"
    '- "para_servidor": 1 a 2 frases técnicas, citando o campo e a regra.\n'
    '- "para_cidadao": 1 a 2 frases simples, sem jargão, dizendo o que ele precisa informar'
    ' ou enviar. Se quem_corrige for só "servidor", escreva "".\n'
    '- "documento_sugerido": documento que comprovaria a correção (ex.: matrícula, habite-se,'
    ' planta), ou "".\n'
    "Nunca estime nem sugira valores numéricos (áreas, anos, CEP): peça o dado e o documento"
    " que o comprova.\n"
    'Use SOMENTE o "trecho_oficial" e os dados da entrada. Se algo não estiver ali, não afirme.\n'
    "Não invente valores, números de lei ou prazos que não estejam na entrada."
)

CHAVES = ("para_servidor", "para_cidadao", "documento_sugerido")
LIMITES = {"para_servidor": 400, "para_cidadao": 400, "documento_sugerido": 120}
# o mesmo CHAT_MODEL do .env.example
MODELO_PADRAO = "hf.co/allenai/OLMoE-1B-7B-0125-Instruct-GGUF:Q4_K_M"

Entrada = dict[str, Any]
Explicacao = dict[str, str]

_NUMERO = re.compile(r"\d+(?:[.,]\d+)*")
_JURIDICO = re.compile(
    r"(?<!\w)(?:lei complementar|lei|decreto|portaria|instru[çc][ãa]o normativa|"
    r"resolu[çc][ãa]o|artigo|prazo|multa|penalidade|san[çc][ãa]o|art\.)(?!\w)",
    re.I,
)
_VEREDITO = re.compile(
    r"est[áa] (?:tudo )?(?:correto|certo|ok|v[áa]lido|regular)|pode(?:m)? (?:ser )?ignora\w*|"
    r"n[ãa]o (?:precisa|[ée] necess[áa]rio|h[áa] necessidade de) (?:corrigir|ajustar|alterar)|"
    r"n[ãa]o h[áa] (?:erro|problema|pend[êe]ncia)|sem (?:erro|problema|pend[êe]ncia)",
    re.I,
)
_VALOR_SUGERIDO = re.compile(
    r"(?:deve(?:ria)?|precisa|tem que) ser (?:de |igual a )?\d[\d.,]*\s*(?:m²|m2|metros)|"
    r"(?:altere|corrija|mude|troque|ajuste|substitua)\w* para (?:o valor )?(?:de )?\d",
    re.I,
)


def _f(s: str) -> float:
    """Converta um texto numérico em float arredondado (para comparar valores).

    Parameters
    ----------
    s : str
        Texto só com dígitos e, no máximo, um ponto decimal.

    Returns
    -------
    float
        Valor com 6 casas.
    """
    return round(float(s), 6)


def _candidatos(tok: str) -> set[float]:
    """Devolva os valores que um token numérico pode representar.

    ``6.404`` pode ser 6,404 ou 6404; ``3960.0`` é 3960; ``6.404,4`` é 6404,4.

    Parameters
    ----------
    tok : str
        Token achado por ``_NUMERO``, com ``.`` e ``,`` como separadores.

    Returns
    -------
    set of float
        Interpretações possíveis do token.
    """
    if "," in tok and "." in tok:
        dec = "," if tok.rfind(",") > tok.rfind(".") else "."
        mil = "." if dec == "," else ","
        return {_f(tok.replace(mil, "").replace(dec, "."))}
    sep = "," if "," in tok else "." if "." in tok else None
    if sep is None:
        return {_f(tok)}
    cands = {_f(tok.replace(sep, "."))} if tok.count(sep) == 1 else set()
    if re.fullmatch(r"\d{1,3}(?:" + re.escape(sep) + r"\d{3})+", tok):
        cands.add(_f(tok.replace(sep, "")))
    return cands or {_f(tok.replace(sep, ""))}


def _numeros(texto: str) -> list[set[float]]:
    """Extraia os números de um texto, cada um como conjunto de interpretações.

    Parameters
    ----------
    texto : str
        Texto livre.

    Returns
    -------
    list of set of float
        Um conjunto de valores possíveis por número achado, na ordem do texto.
    """
    return [_candidatos(t) for t in _NUMERO.findall(texto)]


def _texto_permitido(entrada: Entrada) -> str:
    """Junte o texto de onde a explicação pode tirar números.

    Na regra geográfica (G), só o que a própria pendência mostra (``problema`` e ``valor``). Nas
    demais, também o trecho oficial, a explicação fixa e o contexto do imóvel.

    Parameters
    ----------
    entrada : dict
        Entrada montada por ``validar.montar_entrada_llm``.

    Returns
    -------
    str
        Texto com os números aceitos na resposta.
    """
    p = entrada.get("pendencia") or {}
    partes = [
        str(entrada.get("inscricao") or ""),
        str(p.get("problema") or ""),
        "" if p.get("valor") is None else str(p["valor"]),
    ]
    if not str(p.get("regra", "")).startswith("G"):
        partes += [str(v) for v in (p.get("explicacao") or {}).values()]
        partes.append(str((entrada.get("trecho_oficial") or {}).get("texto") or ""))
        partes += [str(v) for v in (entrada.get("contexto_do_imovel") or {}).values()]
    return " ".join(partes)


def _texto_completo(entrada: Entrada) -> str:
    """Junte todos os textos recebidos pela LLM (para conferir leis, decretos e prazos citados).

    Parameters
    ----------
    entrada : dict
        Entrada montada por ``validar.montar_entrada_llm``.

    Returns
    -------
    str
        Texto permitido, trecho oficial e trechos dos documentos.
    """
    extras = " ".join(str(t.get("texto") or "") for t in entrada.get("trechos_documentos") or [])
    oficial = str((entrada.get("trecho_oficial") or {}).get("texto") or "")
    return _texto_permitido(entrada) + " " + oficial + " " + extras


def validar_explicacao(
    resposta: object, entrada: Entrada
) -> tuple[bool, list[str], Explicacao | None]:
    """Confira a resposta da LLM antes de mostrá-la.

    Rejeita: estrutura errada; texto longo demais; número que não está na entrada; lei, decreto,
    prazo etc. que não aparece nos textos recebidos; veredito (a decisão é da regra); valor
    sugerido para preencher. Quando só o servidor corrige, o texto do cidadão é zerado.

    Parameters
    ----------
    resposta : object
        JSON devolvido pela LLM, já lido.
    entrada : dict
        Entrada enviada à LLM (``validar.montar_entrada_llm``).

    Returns
    -------
    tuple
        ``(ok, motivos, explicacao_limpa)``: ``ok`` é bool, ``motivos`` lista os problemas e
        ``explicacao_limpa`` (dict com as 3 chaves) só vem preenchida quando ``ok``.
    """
    if not isinstance(resposta, dict):
        return False, ["a resposta não é um objeto JSON"], None
    pend = entrada.get("pendencia") or {}
    motivos: list[str] = []
    limpa: Explicacao = {}
    for k in CHAVES:
        v = resposta.get(k)
        if not isinstance(v, str):
            motivos.append(f"campo '{k}' ausente ou não é texto")
            continue
        v = v.strip()
        if len(v) > LIMITES[k]:
            motivos.append(f"'{k}' passa de {LIMITES[k]} caracteres ({len(v)})")
        limpa[k] = v
    if motivos:
        return False, motivos, None
    if pend.get("quem_corrige") == "servidor":
        limpa["para_cidadao"] = ""  # o cidadão não recebe pedido de algo que só o servidor corrige
    elif not limpa["para_cidadao"]:
        motivos.append("'para_cidadao' vazio, mas o cidadão participa da correção")
    if not limpa["para_servidor"]:
        motivos.append("'para_servidor' vazio")

    texto = " ".join(limpa.values())
    permitidos = _numeros(_texto_permitido(entrada))
    for tok, cands in zip(_NUMERO.findall(texto), _numeros(texto), strict=True):
        if not any(cands & p for p in permitidos):
            motivos.append(f"número '{tok}' não está na entrada")
    completo = _texto_completo(entrada)
    for m in _JURIDICO.finditer(texto):
        t = m.group(0)
        if not re.search(r"(?<!\w)" + re.escape(t) + r"(?!\w)", completo, re.I):
            motivos.append(f"citou '{t}', que não aparece nos textos recebidos")
    if _VEREDITO.search(texto):
        motivos.append("a resposta dá um veredito sobre o registro (a decisão é da regra)")
    if _VALOR_SUGERIDO.search(texto):
        motivos.append("a resposta sugere um valor para preencher")
    return (not motivos), motivos, (None if motivos else limpa)


def explicacao_fixa(entrada: Entrada) -> Explicacao:
    """Devolva o texto fixo do regras_sinter_v1_12.json para a pendência (não usa LLM).

    Parameters
    ----------
    entrada : dict
        Entrada montada por ``validar.montar_entrada_llm``.

    Returns
    -------
    dict
        ``para_servidor``, ``para_cidadao`` e ``documento_sugerido`` (texto vazio se faltar).
    """
    ex = (entrada.get("pendencia") or {}).get("explicacao") or {}
    return {k: str(ex.get(k) or "") for k in CHAVES}


def _carregar_json(texto: str) -> object:
    """Leia o JSON da resposta, aceitando a cerca de código que alguns modelos acrescentam.

    Parameters
    ----------
    texto : str
        Conteúdo da mensagem do modelo.

    Returns
    -------
    object
        JSON lido.
    """
    t = texto.strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t)
    return json.loads(t)


def chamar_llm(entrada: Entrada, timeout: float | None = None) -> object:
    """Peça a explicação ao servidor configurado e devolva o JSON da resposta (sem validar).

    Parameters
    ----------
    entrada : dict
        Entrada montada por ``validar.montar_entrada_llm``.
    timeout : float, optional
        Timeout em segundos. Padrão: ``LLM_TIMEOUT_S`` ou 120.

    Returns
    -------
    object
        JSON lido da mensagem do modelo. Erros de rede ou de leitura sobem como exceção.
    """
    import httpx  # só na chamada: validar_explicacao não precisa de rede

    timeout = timeout or float(os.getenv("LLM_TIMEOUT_S", "120"))
    mensagens = [
        {"role": "system", "content": SISTEMA},
        {"role": "user", "content": json.dumps(entrada, ensure_ascii=False)},
    ]
    if os.getenv("LLM_API", "ollama").lower() == "openai":
        base = os.getenv("LLM_BASE_URL", "http://127.0.0.1:8080").rstrip("/")
        r = httpx.post(
            f"{base}/v1/chat/completions",
            timeout=timeout,
            json={
                "model": os.getenv("LLM_MODEL") or os.getenv("CHAT_MODEL") or "default",
                "temperature": 0,
                "response_format": {"type": "json_object"},
                "messages": mensagens,
            },
        )
        r.raise_for_status()
        return _carregar_json(r.json()["choices"][0]["message"]["content"])
    base = os.getenv("LLM_BASE_URL") or os.getenv("OLLAMA_URL") or "http://127.0.0.1:11434"
    r = httpx.post(
        f"{base.rstrip('/')}/api/chat",
        timeout=timeout,
        json={
            "model": os.getenv("LLM_MODEL") or os.getenv("CHAT_MODEL") or MODELO_PADRAO,
            "stream": False,
            "format": "json",
            "keep_alive": "30m",
            "messages": mensagens,
            "options": {
                "num_ctx": int(os.getenv("CHAT_NUM_CTX", "4096")),
                "num_predict": int(os.getenv("CHAT_MAX_TOKENS", "512")),
                "temperature": 0,
            },
        },
    )
    r.raise_for_status()
    return _carregar_json(r.json()["message"]["content"])


def explicar_seguro(
    entrada: Entrada, chamar: Callable[[Entrada], object] | None = None
) -> dict[str, Any]:
    """Devolva a explicação pronta para a tela, validada ou, se preciso, o texto fixo.

    Nunca levanta erro por falha da LLM: indisponível ou resposta rejeitada cai no texto fixo, e
    ``motivos_rejeicao`` diz o porquê.

    Parameters
    ----------
    entrada : dict
        Entrada montada por ``validar.montar_entrada_llm``.
    chamar : callable, optional
        Função ``entrada -> JSON`` que substitui ``chamar_llm`` (testes).

    Returns
    -------
    dict
        ``para_servidor``, ``para_cidadao``, ``documento_sugerido``, ``origem`` (``"llm"`` se a
        resposta passou na validação, ``"regra"`` se veio do texto fixo) e ``motivos_rejeicao``.
    """
    try:
        bruta = (chamar or chamar_llm)(entrada)
    except Exception as e:  # rede, timeout, JSON quebrado: o fallback cobre tudo
        return {
            **explicacao_fixa(entrada),
            "origem": "regra",
            "motivos_rejeicao": [f"LLM indisponível ou resposta ilegível: {type(e).__name__}: {e}"],
        }
    ok, motivos, limpa = validar_explicacao(bruta, entrada)
    if ok and limpa is not None:
        return {**limpa, "origem": "llm", "motivos_rejeicao": []}
    return {**explicacao_fixa(entrada), "origem": "regra", "motivos_rejeicao": motivos}
