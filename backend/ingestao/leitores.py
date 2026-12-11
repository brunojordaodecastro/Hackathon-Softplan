"""Leitura de arquivos de texto para a ingestao."""

from __future__ import annotations

import hashlib
from collections.abc import Iterable
from pathlib import Path

from dados.modelos import Documento

EXTENSOES_SUPORTADAS = frozenset({".txt", ".md"})
"""Extensoes de arquivo aceitas pela ingestao."""


def ler_documento(caminho: str | Path) -> Documento:
    r"""Leia um arquivo de texto e o converta em :class:`Documento`.

    O arquivo e lido como UTF-8 (com ou sem BOM) e as quebras de linha
    ``\r\n`` e ``\r`` viram ``\n``. O ``id`` do documento e o SHA-256 do
    texto ja normalizado, entao o mesmo conteudo gera o mesmo ``id``
    independentemente do sistema operacional que salvou o arquivo.

    Parameters
    ----------
    caminho : str or Path
        Caminho do arquivo ``.txt`` ou ``.md``.

    Returns
    -------
    Documento
        Documento com ``id``, caminho absoluto, nome e texto.

    Raises
    ------
    FileNotFoundError
        Se o arquivo nao existir.
    ValueError
        Se a extensao nao for suportada.
    UnicodeDecodeError
        Se o arquivo nao estiver em UTF-8.
    """
    arquivo = Path(caminho).resolve()
    if not arquivo.is_file():
        raise FileNotFoundError(f"Arquivo nao encontrado: {arquivo}")
    if arquivo.suffix.lower() not in EXTENSOES_SUPORTADAS:
        raise ValueError(
            f"Extensao '{arquivo.suffix}' nao suportada. "
            f"Use: {', '.join(sorted(EXTENSOES_SUPORTADAS))}"
        )
    texto = arquivo.read_text(encoding="utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    return Documento(
        id=hashlib.sha256(texto.encode("utf-8")).hexdigest(),
        caminho=arquivo.as_posix(),
        nome=arquivo.name,
        texto=texto,
    )


def listar_arquivos(
    pasta: str | Path, recursivo: bool = True, extensoes: Iterable[str] = EXTENSOES_SUPORTADAS
) -> list[Path]:
    """Lista os arquivos suportados de uma pasta.

    Parameters
    ----------
    pasta : str or Path
        Pasta a percorrer.
    recursivo : bool, optional
        Se ``True`` (padrao), inclui subpastas.
    extensoes : Iterable of str, optional
        Extensoes aceitas, com ponto e em minusculas.

    Returns
    -------
    list of Path
        Arquivos encontrados, em ordem alfabetica de caminho.

    Raises
    ------
    NotADirectoryError
        Se ``pasta`` nao for uma pasta existente.
    """
    raiz = Path(pasta)
    if not raiz.is_dir():
        raise NotADirectoryError(f"Pasta nao encontrada: {raiz}")
    aceitas = {e.lower() for e in extensoes}
    candidatos = raiz.rglob("*") if recursivo else raiz.iterdir()
    return sorted(p for p in candidatos if p.is_file() and p.suffix.lower() in aceitas)
