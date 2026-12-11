"""Fusao de listas ranqueadas com Reciprocal Rank Fusion (RRF)."""
from __future__ import annotations

from collections.abc import Hashable, Sequence


def fundir_rrf(listas: Sequence[Sequence[Hashable]], k: int = 60) -> list[tuple[Hashable, float]]:
    """Combina varias listas ranqueadas em uma so, usando RRF.

    Cada item recebe ``sum(1 / (k + posicao))`` somando todas as listas em
    que aparece, com ``posicao`` comecando em 1. So a posicao importa, entao
    pontuacoes de escalas diferentes (cosseno e BM25) podem ser combinadas
    sem normalizacao. Itens que aparecem em varias listas sobem.

    Parameters
    ----------
    listas : Sequence of Sequence of Hashable
        Listas de identificadores, cada uma ordenada do mais para o menos
        relevante. Repeticoes dentro de uma mesma lista contam so a primeira
        posicao.
    k : int, optional
        Constante de suavizacao. Valores maiores diminuem a vantagem das
        primeiras posicoes. O padrao 60 vem do artigo original do RRF.

    Returns
    -------
    list of tuple (Hashable, float)
        Pares ``(id, pontuacao_rrf)`` em ordem decrescente de pontuacao.
        Empates mantem a ordem da primeira aparicao.

    Raises
    ------
    ValueError
        Se ``k`` for menor que 1.
    """
    if k < 1:
        raise ValueError("k deve ser >= 1")
    pontuacao: dict[Hashable, float] = {}
    for lista in listas:
        vistos: set[Hashable] = set()
        for posicao, item in enumerate(lista, start=1):
            if item in vistos:
                continue
            vistos.add(item)
            pontuacao[item] = pontuacao.get(item, 0.0) + 1.0 / (k + posicao)
    return sorted(pontuacao.items(), key=lambda par: par[1], reverse=True)
