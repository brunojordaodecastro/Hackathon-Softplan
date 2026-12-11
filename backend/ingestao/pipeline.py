"""Orquestracao da ingestao: arquivo -> chunks -> vetores -> Neo4j."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

from backend.ingestao.chunker import dividir_em_chunks
from backend.ingestao.leitores import ler_documento, listar_arquivos
from dados.modelos import Chunk, Documento

log = logging.getLogger(__name__)

Status = Literal["ingerido", "ignorado", "vazio", "erro"]


class Tokenizador(Protocol):
    """Interface minima de tokenizador usada pelo pipeline."""

    def comprimentos_em_bytes(self, texto: str) -> list[int]:
        """Devolve o comprimento em bytes UTF-8 de cada token do texto."""
        ...


class GeradorEmbedding(Protocol):
    """Interface minima de gerador de embeddings usada pelo pipeline."""

    def gerar(self, textos: Sequence[str]) -> list[list[float]]:
        """Devolve um vetor por texto, na mesma ordem."""
        ...


class Repositorio(Protocol):
    """Interface minima de persistencia usada pelo pipeline."""

    def documento_existe(self, documento_id: str) -> bool:
        """Indica se o documento ja foi gravado."""
        ...

    def salvar(self, documento: Documento, chunks: Sequence[Chunk]) -> int:
        """Grava o documento e os chunks; devolve quantos chunks gravou."""
        ...


@dataclass(frozen=True)
class ResultadoIngestao:
    """Resultado da ingestao de um arquivo.

    Attributes
    ----------
    caminho : str
        Caminho do arquivo processado.
    status : {"ingerido", "ignorado", "vazio", "erro"}
        ``"ingerido"``: gravado no banco. ``"ignorado"``: o mesmo conteudo
        ja estava no banco. ``"vazio"``: arquivo sem texto. ``"erro"``:
        falha descrita em ``erro``.
    documento_id : str or None
        ``id`` do documento, se o arquivo chegou a ser lido.
    n_chunks : int
        Chunks gravados (0 quando nada foi gravado).
    n_tokens : int
        Tokens do documento inteiro (0 quando nao foi tokenizado).
    erro : str or None
        Mensagem de erro quando ``status == "erro"``.
    """

    caminho: str
    status: Status
    documento_id: str | None = None
    n_chunks: int = 0
    n_tokens: int = 0
    erro: str | None = None


class PipelineIngestao:
    """Executa a ingestao de documentos no Neo4j.

    Etapas para cada arquivo:

    1. Le o arquivo e calcula o ``id`` (SHA-256 do conteudo).
    2. Pula o arquivo se o mesmo conteudo ja estiver no banco.
    3. Tokeniza com o tokenizador do modelo de embedding.
    4. Divide em chunks estaticos de ``tokens_por_chunk`` tokens.
    5. Gera um vetor por chunk.
    6. Grava documento, chunks e vetores em uma unica transacao.

    Parameters
    ----------
    tokenizador : Tokenizador
        Normalmente um :class:`~backend.ingestao.tokenizador.TokenizadorLlama`.
    gerador_embedding : GeradorEmbedding
        Normalmente um :class:`~backend.ingestao.embeddings.ClienteEmbedding`.
    repositorio : Repositorio
        Normalmente um :class:`~dados.repositorio.RepositorioDocumentos`.
    tokens_por_chunk : int, optional
        Tamanho fixo de cada chunk, em tokens. O padrao e 1024.
    """

    def __init__(
        self,
        tokenizador: Tokenizador,
        gerador_embedding: GeradorEmbedding,
        repositorio: Repositorio,
        tokens_por_chunk: int = 1024,
    ) -> None:
        if tokens_por_chunk < 1:
            raise ValueError("tokens_por_chunk deve ser >= 1")
        self._tokenizador = tokenizador
        self._embedding = gerador_embedding
        self._repositorio = repositorio
        self._tokens_por_chunk = tokens_por_chunk

    def ingerir_arquivo(self, caminho: str | Path, forcar: bool = False) -> ResultadoIngestao:
        """Ingere um unico arquivo.

        Parameters
        ----------
        caminho : str or Path
            Arquivo ``.txt`` ou ``.md``.
        forcar : bool, optional
            Se ``True``, reprocessa mesmo que o conteudo ja esteja no banco.

        Returns
        -------
        ResultadoIngestao
            Status ``"ingerido"``, ``"ignorado"`` ou ``"vazio"``.

        Raises
        ------
        FileNotFoundError, ValueError, UnicodeDecodeError
            Repassados de :func:`~backend.ingestao.leitores.ler_documento`.
        ErroTokenizacao, ErroEmbedding
            Se o ``llama-server`` falhar.
        neo4j.exceptions.Neo4jError
            Se a gravacao falhar. Nesse caso nada e gravado.
        """
        documento = ler_documento(caminho)
        if not documento.texto.strip():
            log.info("Arquivo vazio: %s", documento.caminho)
            return ResultadoIngestao(documento.caminho, "vazio", documento.id)
        if not forcar and self._repositorio.documento_existe(documento.id):
            log.info("Conteudo ja ingerido: %s", documento.caminho)
            return ResultadoIngestao(documento.caminho, "ignorado", documento.id)

        comprimentos = self._tokenizador.comprimentos_em_bytes(documento.texto)
        trechos = dividir_em_chunks(documento.texto, comprimentos, self._tokens_por_chunk)
        vetores = self._embedding.gerar([t.texto for t in trechos])
        chunks = [
            Chunk(
                id=f"{documento.id}:{t.indice}",
                documento_id=documento.id,
                indice=t.indice,
                texto=t.texto,
                n_tokens=t.n_tokens,
                embedding=v,
            )
            for t, v in zip(trechos, vetores, strict=True)
        ]
        gravados = self._repositorio.salvar(documento, chunks)
        log.info(
            "Ingerido %s: %d tokens, %d chunks", documento.caminho, len(comprimentos), gravados
        )
        return ResultadoIngestao(
            documento.caminho, "ingerido", documento.id, gravados, len(comprimentos)
        )

    def ingerir_pasta(
        self, pasta: str | Path, recursivo: bool = True, forcar: bool = False
    ) -> list[ResultadoIngestao]:
        """Ingere todos os arquivos suportados de uma pasta.

        Um arquivo com falha nao interrompe os demais: o erro fica
        registrado no resultado dele com status ``"erro"``.

        Parameters
        ----------
        pasta : str or Path
            Pasta com os documentos.
        recursivo : bool, optional
            Se ``True`` (padrao), inclui subpastas.
        forcar : bool, optional
            Se ``True``, reprocessa arquivos ja ingeridos.

        Returns
        -------
        list of ResultadoIngestao
            Um resultado por arquivo, em ordem alfabetica de caminho.

        Raises
        ------
        NotADirectoryError
            Se ``pasta`` nao existir.
        """
        resultados = []
        for arquivo in listar_arquivos(pasta, recursivo=recursivo):
            try:
                resultados.append(self.ingerir_arquivo(arquivo, forcar=forcar))
            except Exception as erro:  # noqa: BLE001 - um arquivo ruim nao para o lote
                log.exception("Falha ao ingerir %s", arquivo)
                resultados.append(
                    ResultadoIngestao(
                        Path(arquivo).resolve().as_posix(),
                        "erro",
                        erro=f"{type(erro).__name__}: {erro}",
                    )
                )
        return resultados
