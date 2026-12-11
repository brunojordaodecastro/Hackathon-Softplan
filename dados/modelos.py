"""Modelos de dados compartilhados entre a ingestao e a persistencia."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Documento:
    """Documento de origem ja lido e convertido em texto.

    Attributes
    ----------
    id : str
        Hash SHA-256 (hexadecimal) do conteudo. Identifica o documento de
        forma unica: o mesmo conteudo sempre gera o mesmo ``id``.
    caminho : str
        Caminho absoluto do arquivo de origem, no formato POSIX.
    nome : str
        Nome do arquivo, com extensao.
    texto : str
        Conteudo completo do documento.
    """

    id: str
    caminho: str
    nome: str
    texto: str = field(repr=False)


@dataclass(frozen=True)
class Chunk:
    """Trecho de um documento, pronto para ser gravado no Neo4j.

    Attributes
    ----------
    id : str
        Identificador do chunk no formato ``"<documento_id>:<indice>"``.
    documento_id : str
        ``id`` do :class:`Documento` ao qual o chunk pertence.
    indice : int
        Posicao do chunk dentro do documento, comecando em 0.
    texto : str
        Texto do chunk.
    n_tokens : int
        Quantidade de tokens do chunk, contada pelo tokenizador do modelo
        de embedding.
    embedding : list of float
        Vetor do chunk gerado pelo modelo de embedding.
    """

    id: str
    documento_id: str
    indice: int
    texto: str = field(repr=False)
    n_tokens: int
    embedding: list[float] = field(repr=False)


@dataclass(frozen=True)
class ChunkEncontrado:
    """Chunk devolvido por uma busca no Neo4j (sem o vetor).

    Attributes
    ----------
    id : str
        Identificador do chunk (``"<documento_id>:<indice>"``).
    documento_id : str
        ``id`` do documento de origem.
    documento_nome : str or None
        Nome do arquivo de origem; ``None`` se o documento nao existir mais.
    indice : int
        Posicao do chunk dentro do documento.
    texto : str
        Texto do chunk.
    n_tokens : int
        Quantidade de tokens do chunk.
    score : float
        Pontuacao devolvida pelo indice: similaridade de cosseno
        normalizada para [0, 1] na busca vetorial, ou BM25 na busca textual.
    """

    id: str
    documento_id: str
    documento_nome: str | None
    indice: int
    texto: str = field(repr=False)
    n_tokens: int
    score: float


@dataclass(frozen=True)
class DocumentoArmazenado:
    """Metadados de um documento ja gravado no Neo4j (sem o texto).

    Attributes
    ----------
    id : str
        SHA-256 do conteudo.
    caminho : str
        Caminho absoluto do arquivo de origem, no formato POSIX.
    nome : str
        Nome do arquivo.
    n_chunks : int
        Quantidade de chunks gravados.
    n_caracteres : int
        Tamanho do texto extraido, em caracteres.
    ingerido_em : str or None
        Data e hora da ingestao em ISO 8601.
    """

    id: str
    caminho: str
    nome: str
    n_chunks: int
    n_caracteres: int
    ingerido_em: str | None
