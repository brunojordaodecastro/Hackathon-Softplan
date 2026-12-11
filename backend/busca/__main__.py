"""Linha de comando da busca.

Uso (a partir da raiz do projeto)::

    python -m backend.busca "Qual banco guarda os vetores?"
    python -m backend.busca "pergunta" --candidatos 30 --top-rapido 10 --top-final 5
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Sequence
from dataclasses import replace

from backend.busca.config import ConfigBusca
from backend.busca.fabrica import criar_servico_busca
from dados.conexao import ConfigNeo4j, criar_driver


def _fmt(valor: float | None) -> str:
    """Formata uma pontuacao opcional com 3 casas.

    Parameters
    ----------
    valor : float or None
        Pontuacao.

    Returns
    -------
    str
        Valor formatado, ou ``"-"`` se ``None``.
    """
    return "-" if valor is None else f"{valor:.3f}"


def main(argv: Sequence[str] | None = None) -> int:
    """Busca os chunks mais relevantes para uma pergunta e mostra o resultado.

    Parameters
    ----------
    argv : Sequence of str or None, optional
        Argumentos da linha de comando. ``None`` usa ``sys.argv[1:]``.

    Returns
    -------
    int
        0 se a busca rodou completa, 2 se degradou (algum aviso), 1 se nao
        encontrou nenhum chunk.
    """
    parser = argparse.ArgumentParser(
        prog="python -m backend.busca", description=__doc__.splitlines()[0]
    )
    parser.add_argument("pergunta")
    parser.add_argument("--candidatos", type=int, help="chunks recuperados do Neo4j (padrao 100)")
    parser.add_argument(
        "--top-rapido", type=int, help="chunks mantidos pelo reranker 0.6B (padrao 20)"
    )
    parser.add_argument("--top-final", type=int, help="chunks entregues ao agente (padrao 10)")
    parser.add_argument(
        "--texto", type=int, default=160, help="caracteres do texto a mostrar por chunk"
    )
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    logging.getLogger("neo4j").setLevel(logging.ERROR)

    config = ConfigBusca.do_ambiente()
    trocas = {
        k: v
        for k, v in {
            "candidatos": args.candidatos,
            "top_rapido": args.top_rapido,
            "top_final": args.top_final,
        }.items()
        if v is not None
    }
    config = replace(config, **trocas)
    config_neo4j = ConfigNeo4j.do_ambiente()

    with criar_driver(config_neo4j) as driver:
        servico = criar_servico_busca(driver, config, database=config_neo4j.database)
        print(
            "Servicos:",
            ", ".join(
                f"{k}={'online' if v else 'OFFLINE'}" for k, v in servico.status_servicos().items()
            ),
        )
        r = servico.buscar(args.pergunta)

    print(f"Candidatos: {r.n_candidatos} | etapas: {' -> '.join(r.etapas)}")
    print("Tempos: " + ", ".join(f"{k}={v:.1f}s" for k, v in r.tempos_s.items()))
    for aviso in r.avisos:
        print(f"AVISO: {aviso}")
    for c in r.chunks:
        trecho = " ".join(c.texto.split())[: args.texto]
        print(
            f"\n#{c.posicao} {c.documento_nome} [chunk {c.indice}] "
            f"denso={_fmt(c.score_rerank_denso)} rapido={_fmt(c.score_rerank_rapido)} "
            f"rrf={c.score_rrf:.4f} vet={_fmt(c.score_vetorial)} bm25={_fmt(c.score_bm25)}"
        )
        print(f"   {trecho}")
    if not r.chunks:
        return 1
    return 0 if r.completa else 2


if __name__ == "__main__":
    sys.exit(main())
