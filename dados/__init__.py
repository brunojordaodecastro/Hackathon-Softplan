"""Camada de dados: conexao, esquema e persistencia no Neo4j."""

from dados.busca import BuscadorChunks, escapar_lucene
from dados.conexao import ConfigNeo4j, criar_driver, verificar_conexao
from dados.esquema import ErroEsquema, criar_esquema, dimensao_indice_vetorial
from dados.modelos import Chunk, ChunkEncontrado, Documento, DocumentoArmazenado
from dados.repositorio import RepositorioDocumentos

__all__ = [
    "BuscadorChunks",
    "Chunk",
    "ChunkEncontrado",
    "ConfigNeo4j",
    "Documento",
    "DocumentoArmazenado",
    "ErroEsquema",
    "RepositorioDocumentos",
    "criar_driver",
    "criar_esquema",
    "dimensao_indice_vetorial",
    "escapar_lucene",
    "verificar_conexao",
]
