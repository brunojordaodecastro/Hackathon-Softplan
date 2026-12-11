"""Busca: recuperacao hibrida no Neo4j seguida de rerank em cascata (0.6B -> 8B)."""

from backend.busca.config import ConfigBusca
from backend.busca.fusao import fundir_rrf
from backend.busca.rerank import ClienteRerank, ErroRerank
from backend.busca.servico import ChunkRanqueado, ResultadoBusca, ServicoBusca

__all__ = [
    "ChunkRanqueado",
    "ClienteRerank",
    "ConfigBusca",
    "ErroRerank",
    "ResultadoBusca",
    "ServicoBusca",
    "fundir_rrf",
]
