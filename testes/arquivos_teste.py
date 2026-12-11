"""Geradores de arquivos PDF e DOCX minimos para os testes (sem bibliotecas externas)."""

import io
import zipfile
from xml.sax.saxutils import escape

_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def pdf_minimo(linhas):
    """Gera um PDF de uma pagina com as linhas de texto (ASCII) em Helvetica."""
    texto = " ".join(
        "(" + linha.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") + ") Tj 0 -16 Td"
        for linha in linhas
    )
    conteudo = f"BT /F1 12 Tf 72 720 Td {texto} ET"
    objetos = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        "/Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(conteudo)} >>\nstream\n{conteudo}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    saida = b"%PDF-1.4\n"
    offsets = []
    for numero, objeto in enumerate(objetos, start=1):
        offsets.append(len(saida))
        saida += f"{numero} 0 obj\n{objeto}\nendobj\n".encode("latin-1")
    inicio_xref = len(saida)
    saida += f"xref\n0 {len(objetos) + 1}\n0000000000 65535 f \n".encode()
    saida += "".join(f"{o:010d} 00000 n \n" for o in offsets).encode()
    saida += (
        f"trailer\n<< /Size {len(objetos) + 1} /Root 1 0 R >>\nstartxref\n{inicio_xref}\n%%EOF\n"
    ).encode()
    return saida


def pdf_sem_texto():
    """PDF valido com uma pagina sem texto (como um PDF escaneado sem OCR)."""
    return pdf_minimo([])


def docx_minimo(paragrafos, tabela=None):
    """Gera um DOCX com paragrafos e, opcionalmente, uma tabela (lista de linhas)."""

    def p(texto):
        return f'<w:p><w:r><w:t xml:space="preserve">{escape(texto)}</w:t></w:r></w:p>'

    corpo = "".join(p(t) for t in paragrafos)
    if tabela:
        corpo += "<w:tbl>"
        for linha in tabela:
            corpo += "<w:tr>" + "".join(f"<w:tc>{p(c)}</w:tc>" for c in linha) + "</w:tr>"
        corpo += "</w:tbl>"
    documento = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:document xmlns:w="{_W}"><w:body>{corpo}</w:body></w:document>'
    )
    tipos = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" ContentType="application/'
        'vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>'
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as pacote:
        pacote.writestr("[Content_Types].xml", tipos)
        pacote.writestr("word/document.xml", documento)
    return buffer.getvalue()
