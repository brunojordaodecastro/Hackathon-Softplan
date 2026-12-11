"""Pre-validador Sinter: importacao, validacao por regras, geoprocessamento e assistente.

Funcionalidade separada do RAG: grava em rotulos proprios do Neo4j
(``:Importacao``, ``:Imovel``, ``:Lote``, ``:Referencia``, ``:Correcao``) e
so consulta o banco de vetores dos documentos como fonte complementar do
assistente.
"""
