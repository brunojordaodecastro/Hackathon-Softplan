"""Testes unitarios da extracao de texto de PDF, DOCX e CSV."""

import zipfile

import pytest

from backend.ingestao.leitores import EXTENSOES_SUPORTADAS, ErroLeitura, ler_documento
from testes.arquivos_teste import docx_minimo, pdf_minimo, pdf_sem_texto


def test_extensoes_do_frontend_sao_suportadas():
    # frontend/src/api.js: ALLOWED_EXTENSIONS = ['pdf', 'docx', 'csv']
    assert {".pdf", ".docx", ".csv"} <= EXTENSOES_SUPORTADAS


# ------------------------------------------------------------------------ PDF


def test_pdf_extrai_texto(tmp_path):
    arquivo = tmp_path / "manual.pdf"
    arquivo.write_bytes(pdf_minimo(["O mascote do projeto e o tatu Bento.", "Linha dois (teste)."]))

    doc = ler_documento(arquivo)

    assert "O mascote do projeto e o tatu Bento." in doc.texto
    assert "Linha dois (teste)." in doc.texto
    assert doc.nome == "manual.pdf"


def test_pdf_sem_texto_devolve_vazio(tmp_path):
    arquivo = tmp_path / "escaneado.pdf"
    arquivo.write_bytes(pdf_sem_texto())
    assert ler_documento(arquivo).texto == ""


def test_pdf_corrompido(tmp_path):
    arquivo = tmp_path / "quebrado.pdf"
    arquivo.write_bytes(b"isto nao e um pdf")
    with pytest.raises(ErroLeitura, match="PDF invalido"):
        ler_documento(arquivo)


# ----------------------------------------------------------------------- DOCX


def test_docx_extrai_paragrafos_e_tabela_em_ordem(tmp_path):
    arquivo = tmp_path / "relatorio.docx"
    arquivo.write_bytes(
        docx_minimo(
            ["Relatório de ações", "O orçamento é de R$ 10 mil."],
            tabela=[["Cidade", "População"], ["Recife", "1,5 milhão"]],
        )
    )

    texto = ler_documento(arquivo).texto

    assert texto == (
        "Relatório de ações\nO orçamento é de R$ 10 mil.\nCidade | População\nRecife | 1,5 milhão"
    )


def test_docx_corrompido(tmp_path):
    arquivo = tmp_path / "quebrado.docx"
    arquivo.write_bytes(b"PK nao e zip")
    with pytest.raises(ErroLeitura, match="DOCX invalido"):
        ler_documento(arquivo)


def test_docx_sem_document_xml(tmp_path):
    arquivo = tmp_path / "vazio.docx"
    with zipfile.ZipFile(arquivo, "w") as z:
        z.writestr("outro.xml", "<a/>")
    with pytest.raises(ErroLeitura):
        ler_documento(arquivo)


# ------------------------------------------------------------------------ CSV


def test_csv_vira_uma_linha_por_registro_com_cabecalho(tmp_path):
    arquivo = tmp_path / "vendas.csv"
    arquivo.write_text("produto,quantidade,cidade\nCafé,10,Recife\nPão,,Olinda\n", encoding="utf-8")

    texto = ler_documento(arquivo).texto

    assert texto == (
        "Linha 1: produto: Café; quantidade: 10; cidade: Recife\n"
        "Linha 2: produto: Pão; cidade: Olinda"
    )


def test_csv_excel_ponto_e_virgula_cp1252(tmp_path):
    arquivo = tmp_path / "excel.csv"
    arquivo.write_bytes("nome;situação\nJoão;ativo\n".encode("cp1252"))
    assert ler_documento(arquivo).texto == "Linha 1: nome: João; situação: ativo"


def test_csv_so_cabecalho_e_vazio(tmp_path):
    (tmp_path / "cab.csv").write_text("a,b\n", encoding="utf-8")
    (tmp_path / "vazio.csv").write_text("\n\n", encoding="utf-8")
    assert ler_documento(tmp_path / "cab.csv").texto == "a; b"
    assert ler_documento(tmp_path / "vazio.csv").texto == ""


def test_csv_colunas_a_mais_recebem_nome(tmp_path):
    arquivo = tmp_path / "extra.csv"
    arquivo.write_text("a\n1,2\n", encoding="utf-8")
    assert ler_documento(arquivo).texto == "Linha 1: a: 1; coluna 2: 2"


def test_id_vem_do_texto_extraido(tmp_path):
    (tmp_path / "x.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    (tmp_path / "y.csv").write_text("a;b\r\n1;2\r\n", encoding="utf-8")
    assert ler_documento(tmp_path / "x.csv").id == ler_documento(tmp_path / "y.csv").id
