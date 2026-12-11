"""Deteccao simples de idioma para garantir respostas em portugues."""

from __future__ import annotations

import re

_PALAVRAS = re.compile(r"[a-záéíóúâêôãõçñü]+")

_PORTUGUES = frozenset(
    [
        "o",
        "os",
        "as",
        "um",
        "uma",
        "uns",
        "umas",
        "do",
        "da",
        "dos",
        "das",
        "no",
        "na",
        "nos",
        "nas",
        "ao",
        "aos",
        "pelo",
        "pela",
        "com",
        "em",
        "é",
        "são",
        "não",
        "você",
        "vocês",
        "está",
        "estão",
        "isso",
        "esse",
        "essa",
        "este",
        "esta",
        "olá",
        "obrigado",
        "também",
        "mas",
        "seu",
        "sua",
        "porque",
        "então",
        "ainda",
        "já",
        "ser",
        "foi",
        "há",
        "tem",
        "têm",
        "pode",
        "posso",
        "ajudar",
        "sobre",
    ]
)
_ESPANHOL = frozenset(
    [
        "el",
        "los",
        "las",
        "un",
        "una",
        "unos",
        "unas",
        "del",
        "al",
        "con",
        "en",
        "es",
        "son",
        "pero",
        "muy",
        "usted",
        "hola",
        "gracias",
        "también",
        "puedo",
        "puede",
        "ayudar",
        "ayudarte",
        "qué",
        "cómo",
        "cuál",
        "hay",
        "tiene",
        "este",
        "esta",
        "eso",
        "porque",
        "entonces",
    ]
)
_INGLES = frozenset(
    [
        "the",
        "an",
        "is",
        "are",
        "was",
        "were",
        "you",
        "your",
        "and",
        "of",
        "to",
        "with",
        "can",
        "could",
        "help",
        "hello",
        "hi",
        "this",
        "that",
        "what",
        "how",
        "which",
        "it",
        "in",
        "for",
        "on",
        "i",
        "we",
        "they",
        "not",
        "do",
        "does",
    ]
)


def pontuacao_idiomas(texto: str) -> dict[str, int]:
    """Conta marcadores de portugues, espanhol e ingles em um texto.

    Palavras que existem nos dois idiomas iberos (``que``, ``de``,
    ``para``) nao contam. Os caracteres ``ã``, ``õ`` e ``ç`` somam para o
    portugues; ``ñ``, ``¿`` e ``¡`` somam para o espanhol.

    Parameters
    ----------
    texto : str
        Texto a analisar.

    Returns
    -------
    dict of str to int
        Pontos de cada idioma, com as chaves ``"pt"``, ``"es"`` e ``"en"``.
    """
    minusculo = texto.lower()
    palavras = _PALAVRAS.findall(minusculo)
    pt = sum(p in _PORTUGUES for p in palavras) + sum(minusculo.count(c) for c in "ãõç")
    es = sum(p in _ESPANHOL and p not in _PORTUGUES for p in palavras)
    es += 2 * sum(minusculo.count(c) for c in "ñ¿¡")
    en = sum(p in _INGLES and p not in _PORTUGUES for p in palavras)
    return {"pt": pt, "es": es, "en": en}


def parece_portugues(texto: str) -> bool:
    """Indica se um texto parece estar em portugues.

    E uma heuristica por palavras frequentes, feita para pegar o caso
    observado do OLMoE responder em espanhol ou ingles. Textos curtos
    demais para decidir (menos de 2 marcadores) contam como portugues,
    para nao refazer respostas como ``"OK"`` ou ``"8084"``.

    Parameters
    ----------
    texto : str
        Resposta do modelo.

    Returns
    -------
    bool
        ``True`` se os marcadores de portugues superarem os de espanhol e
        os de ingles, ou se nao houver marcadores suficientes.
    """
    p = pontuacao_idiomas(texto)
    if p["pt"] + p["es"] + p["en"] < 2:
        return True
    return p["pt"] > max(p["es"], p["en"])
