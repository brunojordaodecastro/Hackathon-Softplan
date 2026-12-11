"""Baixa os documentos oficiais do Sinter/CIB e monta a base de consulta (RAG) local.

Rode na sua máquina (precisa de internet com acesso ao gov.br):
    pip install requests pypdf beautifulsoup4
    python baixar_documentos.py

Saída:
    rag/docs/           os arquivos originais
    rag/rag_chunks.jsonl  texto em trechos (~1.500 caracteres), com fonte e página
    rag/relatorio.txt   o que baixou e o que falhou
"""

from __future__ import annotations

import io
import json
import os
import re
import time
from collections.abc import Iterator

import requests

AQUI = os.path.dirname(os.path.abspath(__file__))
DOCS = os.path.join(AQUI, "docs")
os.makedirs(DOCS, exist_ok=True)

FONTES = [
    # (nome do arquivo, url, descrição)
    (
        "01_manual_operacional_v1-12.pdf",
        "https://www.gov.br/receitafederal/pt-br/acesso-a-informacao/acoes-e-programas/programas-e-atividades/sinter/cib/manualoperacional_v1-12-3.pdf",
        "Manual Operacional Sinter – API de Unidades Imobiliárias v1.12 (11/12/2025). Principal.",
    ),
    (
        "02_manual_operacional_enat.pdf",
        "https://enat.receita.economia.gov.br/pt-br/area_nacional/areas_interesse/sinter/manual-operacional/at_download/file",
        "Cópia do manual no portal ENAT (conferir se é a mesma versão).",
    ),
    (
        "03_perguntas_respostas_2026-07-10.pdf",
        "https://www.gov.br/receitafederal/pt-br/acesso-a-informacao/acoes-e-programas/programas-e-atividades/sinter/municipios/20260710-perguntas-e-respostas.pdf",
        "Perguntas e respostas da Receita para municípios (10/07/2026).",
    ),
    (
        "04_orientacoes_pos_adesao_001v6.pdf",
        "https://www.gov.br/receitafederal/pt-br/acesso-a-informacao/acoes-e-programas/programas-e-atividades/sinter/municipios/comunicado-001v6-orientacoes-pos-adesao.pdf",
        "Comunicado 001v6: orientações pós-adesão, envio NDJSON, ambientes.",
    ),
    (
        "05_apresentacao_live_2026-09-23.pdf",
        "https://www.gov.br/receitafederal/pt-br/centrais-de-conteudo/publicacoes/apresentacoes/apresentacoes-do-sinter/20260923-apresentacao-live.pdf",
        "Apresentação da live da Receita sobre integração dos municípios (23/09/2026).",
    ),
    (
        "06_roteiro_tecnico_integracao_2023.pdf",
        "https://enat.receita.economia.gov.br/pt-br/area_nacional/areas_interesse/sinter/roteiro-tecnico-de-integracao-ao-sinter-1/at_download/file",
        "Roteiro técnico de integração (2023): inclui regras geográficas"
        " (lote fora do limite municipal).",
    ),
    (
        "07_cnm_nota_tecnica_16_2026.pdf",
        "https://cnm.org.br/storage/biblioteca/2026/Notas_Tecnicas/2026_NT_16_FIN_Sinter_CIB_preparacao_cadastro_imobiliarios_para_reforma_tributaria.pdf",
        "CNM, Nota Técnica 16/2026: preparação dos cadastros imobiliários.",
    ),
    (
        "08_cnm_orientacoes_acesso_2026-07-27.pdf",
        "https://cnm.org.br/storage/noticias/2026/Links/27072026_Orienta%C3%A7%C3%B5es%20aos%20Munic%C3%ADpios%20para%20acesso%20ao%20Sinter.pdf",
        "CNM: orientações de acesso ao Sinter (ambientes de testes e produção).",
    ),
    (
        "09_decreto_11208_2022.html",
        "https://planalto.gov.br/ccivil_03/_Ato2019-2022/2022/Decreto/D11208.htm",
        "Decreto 11.208/2022: Sinter e CIB.",
    ),
    (
        "10_lc_214_2025.html",
        "https://www.planalto.gov.br/ccivil_03/leis/lcp/lcp214.htm",
        "LC 214/2025 (Reforma Tributária). Arquivo grande; interessam os arts. 265 e 266."
        " URL padrão do Planalto, conferir.",
    ),
    (
        "11_servico_integrar_ao_sinter.html",
        "https://www.gov.br/pt-br/servicos/integrar-ao-sinter",
        "Página de serviço gov.br: etapas de integração.",
    ),
    (
        "12_tcesc_alerta_cib_2026-10-05.html",
        "https://www.tcesc.tc.br/radiover/70357",
        "TCE-SC: 225 de 295 municípios aderiram, 29 com CIB ativo; prazo do interior 01/01/2027.",
    ),
]
# Não baixado automaticamente (página montada por JavaScript):
# https://docs.receitafederal.gov.br/sinter/literal/
# A IN RFB 2.275/2025 não entrou porque não temos o link oficial conferido.
# Baixar pelo site de normas da Receita.

UA = {"User-Agent": "Mozilla/5.0 (hackathon-futures; uso de pesquisa)"}


def texto_pdf(conteudo: bytes) -> list[tuple[int, str]]:
    """Extraia o texto de um PDF, página por página.

    Parameters
    ----------
    conteudo : bytes
        Conteúdo do PDF.

    Returns
    -------
    list of tuple
        Pares ``(número da página, texto)``.
    """
    from pypdf import PdfReader

    leitor = PdfReader(io.BytesIO(conteudo))
    return [(i + 1, (p.extract_text() or "")) for i, p in enumerate(leitor.pages)]


def texto_html(conteudo: bytes) -> list[tuple[int, str]]:
    """Extraia o texto de uma página HTML.

    Script, estilo, navegação, cabeçalho e rodapé ficam de fora.

    Parameters
    ----------
    conteudo : bytes
        Conteúdo do HTML.

    Returns
    -------
    list of tuple
        Lista com um par ``(1, texto)``.
    """
    from bs4 import BeautifulSoup

    s = BeautifulSoup(conteudo, "html.parser")
    for t in s(["script", "style", "nav", "header", "footer"]):
        t.decompose()
    return [(1, s.get_text("\n"))]


def fatiar(texto: str, tam: int = 1500, sobra: int = 200) -> Iterator[str]:
    """Fatie o texto em trechos com sobreposição.

    Antes, normaliza espaços e quebras de linha.

    Parameters
    ----------
    texto : str
        Texto de uma página.
    tam : int, optional
        Tamanho de cada trecho, em caracteres.
    sobra : int, optional
        Sobreposição entre trechos vizinhos, em caracteres.

    Returns
    -------
    Iterator of str
        Trechos, um por vez.
    """
    texto = re.sub(r"[ \t]+", " ", re.sub(r"\n{3,}", "\n\n", texto)).strip()
    i = 0
    while i < len(texto):
        yield texto[i : i + tam]
        i += tam - sobra


def main() -> None:
    """Baixe os documentos oficiais de ``FONTES`` e gere ``rag_chunks.jsonl``.

    Também grava ``relatorio.txt`` com o que baixou e o que falhou.

    Returns
    -------
    None
        Grava os arquivos ao lado do script e imprime o relatório.
    """
    rel, n = [], 0
    with open(os.path.join(AQUI, "rag_chunks.jsonl"), "w", encoding="utf-8") as saida:
        for nome, url, desc in FONTES:
            caminho = os.path.join(DOCS, nome)
            try:
                r = requests.get(url, headers=UA, timeout=60)
                r.raise_for_status()
                with open(caminho, "wb") as arq:
                    arq.write(r.content)
                paginas = texto_pdf(r.content) if nome.endswith(".pdf") else texto_html(r.content)
                k = 0
                for pag, txt in paginas:
                    for trecho in fatiar(txt):
                        if len(trecho.strip()) < 80:
                            continue
                        saida.write(
                            json.dumps(
                                {
                                    "fonte": nome,
                                    "descricao": desc,
                                    "url": url,
                                    "pagina": pag,
                                    "texto": trecho,
                                },
                                ensure_ascii=False,
                            )
                            + "\n"
                        )
                        k += 1
                n += k
                rel.append(f"OK    {nome}  ({len(r.content) // 1024} KB, {k} trechos)")
            except Exception as e:  # um documento fora do ar não para os outros
                rel.append(f"FALHOU {nome}  {url}  -> {e}")
            time.sleep(1)
    rel.append(f"\nTotal: {n} trechos em rag_chunks.jsonl")
    with open(os.path.join(AQUI, "relatorio.txt"), "w", encoding="utf-8") as arq:
        arq.write("\n".join(rel))
    print("\n".join(rel))


if __name__ == "__main__":
    main()
