"""Inicia a API na porta 8000 (o proxy do Vite em ``frontend`` aponta para ela).

Uso (a partir da raiz do projeto)::

    python -m backend.api
"""

from __future__ import annotations

import logging

import uvicorn


def main() -> None:
    """Sobe o ``uvicorn`` com a aplicacao criada por :func:`backend.api.app.create_app`.

    Returns
    -------
    None
    """
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    logging.getLogger("neo4j").setLevel(logging.ERROR)
    uvicorn.run("backend.api.app:create_app", factory=True, host="127.0.0.1", port=8000)


if __name__ == "__main__":
    main()
