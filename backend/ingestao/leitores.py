"""Leitura de arquivos (TXT, MD, PDF, DOCX e CSV) para a ingestao."""

from __future__ import annotations

import csv
import hashlib
import io
import zipfile
from collections.abc import Callable, Iterable
from pathlib import Path
from xml.etree import ElementTree

from dados.modelos import Documento

EXTENSOES_SUPORTADAS = frozenset({".txt", ".md", ".pdf", ".docx", ".csv"})
"""Extensoes de arquivo aceitas pela ingestao."""

MAX_XML_DOCX = 50 * 1024 * 1024
"""Tamanho maximo, descompactado, do ``word/document.xml`` (protege contra zip bomb)."""

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


class ErroLeitura(ValueError):
    """O arquivo esta corrompido, protegido ou em formato que nao pode ser lido."""


def ler_documento(caminho: str | Path) -> Documento:
    r"""Leia um arquivo e o converta em :class:`Documento`.

    O texto e extraido conforme a extensao:

    * ``.txt`` e ``.md``: lidos como UTF-8 (com ou sem BOM);
    * ``.pdf``: texto de cada pagina, separado por linha em branco
      (PDFs escaneados, so com imagem, nao tem texto);
    * ``.docx``: paragrafos e tabelas (celulas separadas por ``" | "``);
    * ``.csv``: uma linha de texto por registro, no formato
      ``"Linha n: coluna: valor; coluna: valor"``, para cada chunk ser
      compreensivel sozinho.

    Depois da extracao, ``\r\n`` e ``\r`` viram ``\n`` e caracteres nulos
    sao removidos. O ``id`` do documento e o SHA-256 desse texto.

    Parameters
    ----------
    caminho : str or Path
        Caminho do arquivo.

    Returns
    -------
    Documento
        Documento com ``id``, caminho absoluto, nome e texto (o texto pode
        ser vazio, por exemplo em um PDF escaneado).

    Raises
    ------
    FileNotFoundError
        Se o arquivo nao existir.
    ValueError
        Se a extensao nao for suportada.
    UnicodeDecodeError
        Se um ``.txt`` ou ``.md`` nao estiver em UTF-8.
    ErroLeitura
        Se um PDF, DOCX ou CSV estiver corrompido ou protegido.
    """
    arquivo = Path(caminho).resolve()
    if not arquivo.is_file():
        raise FileNotFoundError(f"Arquivo nao encontrado: {arquivo}")
    leitor = _LEITORES.get(arquivo.suffix.lower())
    if leitor is None:
        raise ValueError(
            f"Extensao '{arquivo.suffix}' nao suportada. "
            f"Use: {', '.join(sorted(EXTENSOES_SUPORTADAS))}"
        )
    texto = leitor(arquivo).replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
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


def _ler_texto(arquivo: Path) -> str:
    """Le um arquivo de texto UTF-8.

    Parameters
    ----------
    arquivo : Path
        Arquivo ``.txt`` ou ``.md``.

    Returns
    -------
    str
        Conteudo, sem BOM.
    """
    return arquivo.read_text(encoding="utf-8-sig")


def _ler_pdf(arquivo: Path) -> str:
    """Extrai o texto das paginas de um PDF com o ``pdfplumber``.

    Parameters
    ----------
    arquivo : Path
        Arquivo ``.pdf``.

    Returns
    -------
    str
        Texto das paginas com texto, separadas por linha em branco. Vazio
        se o PDF so tiver imagens.

    Raises
    ------
    ErroLeitura
        Se o PDF estiver corrompido ou protegido por senha.
    """
    import pdfplumber

    try:
        with pdfplumber.open(arquivo) as pdf:
            paginas = [(pagina.extract_text() or "").strip() for pagina in pdf.pages]
    except Exception as erro:  # noqa: BLE001 - o pdfminer tem varias excecoes proprias
        raise ErroLeitura(f"PDF invalido ou protegido: {type(erro).__name__}: {erro}") from erro
    return "\n\n".join(p for p in paginas if p)


def _ler_docx(arquivo: Path) -> str:
    """Extrai paragrafos e tabelas de um DOCX, na ordem do documento.

    Le o ``word/document.xml`` direto do pacote ZIP, sem dependencias
    externas. Cabecalhos, rodapes e caixas de texto ficam de fora.

    Parameters
    ----------
    arquivo : Path
        Arquivo ``.docx``.

    Returns
    -------
    str
        Um paragrafo por linha; cada linha de tabela vira
        ``"celula | celula"``.

    Raises
    ------
    ErroLeitura
        Se o arquivo nao for um DOCX valido ou o XML for grande demais.
    """
    try:
        with zipfile.ZipFile(arquivo) as pacote:
            info = pacote.getinfo("word/document.xml")
            if info.file_size > MAX_XML_DOCX:
                raise ErroLeitura("DOCX grande demais depois de descompactado")
            raiz = ElementTree.fromstring(pacote.read(info))
    except (zipfile.BadZipFile, KeyError, ElementTree.ParseError) as erro:
        raise ErroLeitura(f"DOCX invalido: {type(erro).__name__}: {erro}") from erro
    corpo = raiz.find(f"{_W}body")
    if corpo is None:
        return ""
    linhas: list[str] = []
    for bloco in corpo:
        if bloco.tag == f"{_W}p":
            linhas.append(_texto_paragrafo(bloco))
        elif bloco.tag == f"{_W}tbl":
            for linha in bloco.iter(f"{_W}tr"):
                celulas = [
                    " ".join(_texto_paragrafo(p) for p in celula.iter(f"{_W}p")).strip()
                    for celula in linha.findall(f"{_W}tc")
                ]
                linhas.append(" | ".join(celulas))
    return "\n".join(linhas).strip()


def _texto_paragrafo(paragrafo: ElementTree.Element) -> str:
    """Junta o texto de um paragrafo do Word.

    Parameters
    ----------
    paragrafo : xml.etree.ElementTree.Element
        Elemento ``w:p``.

    Returns
    -------
    str
        Texto dos ``w:t``, com ``w:tab`` como tabulacao e ``w:br`` como
        quebra de linha.
    """
    partes: list[str] = []
    for elemento in paragrafo.iter():
        if elemento.tag == f"{_W}t":
            partes.append(elemento.text or "")
        elif elemento.tag == f"{_W}tab":
            partes.append("\t")
        elif elemento.tag in (f"{_W}br", f"{_W}cr"):
            partes.append("\n")
    return "".join(partes)


def _ler_csv(arquivo: Path) -> str:
    """Converta um CSV em texto, uma linha por registro com os nomes das colunas.

    A codificacao e testada nesta ordem: UTF-8 (com ou sem BOM), depois
    Windows-1252 (padrao do Excel em portugues). O separador (``,``, ``;``,
    tabulacao ou ``|``) e detectado automaticamente.

    Parameters
    ----------
    arquivo : Path
        Arquivo ``.csv``. A primeira linha deve ser o cabecalho.

    Returns
    -------
    str
        ``"Linha 1: coluna: valor; coluna: valor"`` por registro. Se o CSV
        so tiver cabecalho, devolve os nomes das colunas. Vazio se nao
        houver conteudo.

    Raises
    ------
    ErroLeitura
        Se o arquivo nao puder ser interpretado como CSV.
    """
    bruto = arquivo.read_bytes()
    try:
        texto = bruto.decode("utf-8-sig")
    except UnicodeDecodeError:
        texto = bruto.decode("cp1252", errors="replace")
    try:
        dialeto: type[csv.Dialect] | csv.Dialect = csv.Sniffer().sniff(
            texto[:8192], delimiters=",;\t|"
        )
    except csv.Error:
        dialeto = csv.excel
    try:
        registros = [
            r for r in csv.reader(io.StringIO(texto), dialeto) if any(c.strip() for c in r)
        ]
    except csv.Error as erro:
        raise ErroLeitura(f"CSV invalido: {erro}") from erro
    if not registros:
        return ""
    cabecalho = [c.strip() or f"coluna {i + 1}" for i, c in enumerate(registros[0])]
    if len(registros) == 1:
        return "; ".join(cabecalho)
    linhas = []
    for numero, registro in enumerate(registros[1:], start=1):
        pares = [
            f"{cabecalho[i] if i < len(cabecalho) else f'coluna {i + 1}'}: {valor.strip()}"
            for i, valor in enumerate(registro)
            if valor.strip()
        ]
        linhas.append(f"Linha {numero}: " + "; ".join(pares))
    return "\n".join(linhas)


_LEITORES: dict[str, Callable[[Path], str]] = {
    ".txt": _ler_texto,
    ".md": _ler_texto,
    ".pdf": _ler_pdf,
    ".docx": _ler_docx,
    ".csv": _ler_csv,
}
