"""Linha de comando do chatbot.

Uso (a partir da raiz do projeto)::

    python -m backend.chatbot "Qual banco guarda os vetores?"
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Sequence

from backend.chatbot.fabrica import criar_agente
from backend.chatbot.ollama import ErroChat
from dados.conexao import ConfigNeo4j, criar_driver


def main(argv: Sequence[str] | None = None) -> int:
    """Faz uma pergunta ao chatbot e mostra a resposta com as fontes.

    Parameters
    ----------
    argv : Sequence of str or None, optional
        Argumentos da linha de comando. ``None`` usa ``sys.argv[1:]``.

    Returns
    -------
    int
        0 se respondeu, 1 se o modelo de chat falhou.
    """
    parser = argparse.ArgumentParser(
        prog="python -m backend.chatbot", description=__doc__.splitlines()[0]
    )
    parser.add_argument("pergunta")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    logging.getLogger("neo4j").setLevel(logging.ERROR)

    config_neo4j = ConfigNeo4j.do_ambiente()
    with criar_driver(config_neo4j) as driver:
        agente, _ = criar_agente(driver, database=config_neo4j.database)
        try:
            r = agente.responder(args.pergunta)
        except ErroChat as erro:
            print(f"ERRO: {erro}")
            return 1

    print(r.resposta)
    print(
        f"\n[{r.modelo} | {r.tokens_prompt} tokens de prompt | "
        f"{len(r.contexto)} de {r.n_recuperados} trechos no contexto]"
    )
    for t in r.contexto:
        print(f"  [{t.numero}] {t.fonte}{' (cortado)' if t.truncado else ''}")
    for aviso in r.avisos:
        print(f"AVISO: {aviso}")
    print("Tempos: " + ", ".join(f"{k}={v:.1f}s" for k, v in r.tempos_s.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
