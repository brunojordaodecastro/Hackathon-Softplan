"""Linha de comando da ingestao.

Uso (a partir da raiz do projeto)::

    python -m backend.ingestao documentos
    python -m backend.ingestao documentos/manual.md --forcar
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Sequence
from pathlib import Path

from backend.ingestao.config import ConfigIngestao
from backend.ingestao.embeddings import ClienteEmbedding
from backend.ingestao.pipeline import PipelineIngestao, ResultadoIngestao
from backend.ingestao.tokenizador import TokenizadorLlama
from dados.conexao import ConfigNeo4j, criar_driver, verificar_conexao
from dados.esquema import criar_esquema
from dados.repositorio import RepositorioDocumentos


def main(argv: Sequence[str] | None = None) -> int:
    """Ingere um arquivo ou uma pasta no Neo4j.

    Parameters
    ----------
    argv : Sequence of str or None, optional
        Argumentos da linha de comando. ``None`` usa ``sys.argv[1:]``.

    Returns
    -------
    int
        Codigo de saida: 0 se nenhum arquivo falhou, 1 caso contrario.
    """
    parser = argparse.ArgumentParser(
        prog="python -m backend.ingestao", description=__doc__.splitlines()[0]
    )
    parser.add_argument("alvo", type=Path, help="arquivo .txt/.md ou pasta com documentos")
    parser.add_argument("--forcar", action="store_true", help="reprocessa arquivos ja ingeridos")
    parser.add_argument("--sem-subpastas", action="store_true", help="nao percorre subpastas")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    logging.getLogger("neo4j").setLevel(logging.ERROR)
    logging.getLogger("httpx").setLevel(logging.WARNING)

    config = ConfigIngestao.do_ambiente()
    config_neo4j = ConfigNeo4j.do_ambiente()
    with criar_driver(config_neo4j) as driver:
        print(f"Neo4j: {verificar_conexao(driver)}")
        criar_esquema(driver, config.embedding_dim, database=config_neo4j.database)
        pipeline = PipelineIngestao(
            TokenizadorLlama(config.embedding_url, timeout_s=config.timeout_s),
            ClienteEmbedding(
                config.embedding_url,
                config.embedding_dim,
                config.lote_embedding,
                timeout_s=config.timeout_s,
            ),
            RepositorioDocumentos(driver, database=config_neo4j.database),
            config.tokens_por_chunk,
        )
        if args.alvo.is_dir():
            resultados = pipeline.ingerir_pasta(args.alvo, not args.sem_subpastas, args.forcar)
        else:
            try:
                resultados = [pipeline.ingerir_arquivo(args.alvo, args.forcar)]
            except Exception as erro:  # noqa: BLE001
                resultados = [
                    ResultadoIngestao(str(args.alvo), "erro", erro=f"{type(erro).__name__}: {erro}")
                ]

    for r in resultados:
        detalhe = r.erro if r.erro else f"{r.n_tokens} tokens, {r.n_chunks} chunks"
        print(f"{r.status:<9} {r.caminho}  ({detalhe})")
    return 1 if any(r.status == "erro" for r in resultados) else 0


if __name__ == "__main__":
    sys.exit(main())
