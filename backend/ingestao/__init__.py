"""Fluxo de ingestao: leitura, chunking por tokens, vetorizacao e gravacao no Neo4j."""

from backend.ingestao.chunker import Trecho, dividir_em_chunks
from backend.ingestao.config import ConfigIngestao
from backend.ingestao.embeddings import ClienteEmbedding, ErroEmbedding
from backend.ingestao.leitores import EXTENSOES_SUPORTADAS, ler_documento, listar_arquivos
from backend.ingestao.pipeline import PipelineIngestao, ResultadoIngestao
from backend.ingestao.tokenizador import ErroTokenizacao, TokenizadorLlama

__all__ = [
    "EXTENSOES_SUPORTADAS",
    "ClienteEmbedding",
    "ConfigIngestao",
    "ErroEmbedding",
    "ErroTokenizacao",
    "PipelineIngestao",
    "ResultadoIngestao",
    "TokenizadorLlama",
    "Trecho",
    "dividir_em_chunks",
    "ler_documento",
    "listar_arquivos",
]
