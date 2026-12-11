"""Integracao da aba Documentos: envio pela API -> leitura -> chunks/vetores no Neo4j -> chat.

Usa a API real (``create_app()``) com o Neo4j, o embedding, o reranker 0.6B e
o Ollama. Os arquivos enviados vao para uma pasta temporaria
(``DOCUMENTOS_DIR``) e todos os documentos sao removidos ao final.
"""

import pytest
from fastapi.testclient import TestClient

from backend.api.app import create_app
from backend.chatbot.idioma import parece_portugues
from dados.busca import BuscadorChunks
from testes.arquivos_teste import docx_minimo, pdf_minimo, pdf_sem_texto

DOCX = docx_minimo(
    ["Projeto Aurora", "O mascote do projeto Aurora é um tatu chamado Bento."],
    tabela=[["Equipe", "Líder"], ["Dados", "Marina"]],
)
PDF = pdf_minimo(["Manual do laboratorio Orion", "O laboratorio Orion fica no terceiro andar."])
CSV = "cidade;produto;sacas\nGaranhuns;café;42\nCaruaru;milho;17\n".encode()


@pytest.fixture(scope="module")
def api(tmp_path_factory, driver, llama_embedding, reranker_rapido, ollama):
    pasta = tmp_path_factory.mktemp("uploads")
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("DOCUMENTOS_DIR", str(pasta))
        mp.setenv("DOCUMENTOS_MAX", "50")
        with TestClient(create_app()) as cliente:
            yield cliente, pasta
            enviados = driver.execute_query(
                "MATCH (d:Documento) WHERE d.caminho STARTS WITH $p RETURN d.id AS id",
                parameters_={"p": pasta.resolve().as_posix()},
            ).records
            for r in enviados:
                cliente.delete(f"/api/documents/{r['id']}")


@pytest.fixture(scope="module")
def enviados(api):
    cliente, _ = api
    respostas = {
        "docx": cliente.post("/api/documents", files={"file": ("aurora.docx", DOCX)}),
        "pdf": cliente.post("/api/documents", files={"file": ("orion.pdf", PDF)}),
        "csv": cliente.post("/api/documents", files={"file": ("vendas café.csv", CSV)}),
    }
    return respostas


def textos_dos_chunks(driver, documento_id):
    return [
        r["texto"]
        for r in driver.execute_query(
            "MATCH (:Documento {id: $id})-[:TEM_CHUNK]->(c:Chunk) RETURN c.texto AS texto "
            "ORDER BY c.indice",
            parameters_={"id": documento_id},
        ).records
    ]


@pytest.mark.parametrize("formato", ["docx", "pdf", "csv"])
def test_envio_cria_documento_com_chunks_e_vetores(enviados, driver, formato):
    r = enviados[formato]
    assert r.status_code == 201, r.text
    doc = r.json()
    assert doc["chunks"] >= 1 and doc["size"] > 0 and doc["uploaded_at"]
    vetores = driver.execute_query(
        "MATCH (:Documento {id: $id})-[:TEM_CHUNK]->(c:Chunk) RETURN size(c.embedding) AS dim",
        parameters_={"id": doc["id"]},
    ).records
    assert vetores and all(v["dim"] == 4096 for v in vetores)


def test_texto_extraido_de_cada_formato(enviados, driver):
    docx = " ".join(textos_dos_chunks(driver, enviados["docx"].json()["id"]))
    pdf = " ".join(textos_dos_chunks(driver, enviados["pdf"].json()["id"]))
    csv = " ".join(textos_dos_chunks(driver, enviados["csv"].json()["id"]))

    assert "tatu chamado Bento" in docx and "Dados | Marina" in docx
    assert "terceiro andar" in pdf
    assert "Linha 1: cidade: Garanhuns; produto: café; sacas: 42" in csv


def test_lista_de_documentos_mostra_os_enviados(api, enviados):
    cliente, pasta = api
    nomes = {d["name"] for d in cliente.get("/api/documents").json()}
    assert {"aurora.docx", "orion.pdf", "vendas café.csv"} <= nomes
    assert {"aurora.docx", "orion.pdf", "vendas café.csv"} <= {p.name for p in pasta.iterdir()}


def test_busca_bm25_encontra_o_csv(enviados, driver):
    achados = BuscadorChunks(driver).buscar_textual("Garanhuns", 10)
    assert achados and achados[0].documento_id == enviados["csv"].json()["id"]


def test_chat_responde_com_base_no_documento_enviado(api, enviados):
    cliente, _ = api
    r = cliente.post(
        "/api/chat",
        json={"message": "Como se chama o mascote do projeto Aurora?", "session_id": "docs-1"},
    )

    assert r.status_code == 200, r.text
    corpo = r.json()
    assert "bento" in corpo["answer"].lower(), corpo["answer"]
    assert parece_portugues(corpo["answer"]), corpo["answer"]
    assert corpo["context"][0]["source"].startswith("aurora.docx")


def test_reenviar_mesmo_nome_substitui_os_chunks(api, enviados, driver):
    cliente, _ = api
    antigo = enviados["pdf"].json()["id"]
    novo_pdf = pdf_minimo(
        ["Manual do laboratorio Orion", "O laboratorio Orion mudou para o subsolo."]
    )

    r = cliente.post("/api/documents", files={"file": ("orion.pdf", novo_pdf)})

    assert r.status_code == 201, r.text
    assert r.json()["id"] != antigo
    assert textos_dos_chunks(driver, antigo) == []
    assert "subsolo" in " ".join(textos_dos_chunks(driver, r.json()["id"]))
    nomes = [d["name"] for d in cliente.get("/api/documents").json()]
    assert nomes.count("orion.pdf") == 1


def test_mesmo_conteudo_nao_duplica(api, enviados):
    cliente, pasta = api
    r = cliente.post("/api/documents", files={"file": ("copia.docx", DOCX)})
    assert r.status_code == 200 and r.json()["name"] == "aurora.docx"
    assert not (pasta / "copia.docx").exists()


@pytest.mark.parametrize(
    "arquivo, status",
    [
        (("escaneado.pdf", pdf_sem_texto()), 422),
        (("quebrado.docx", b"nao e zip"), 422),
        (("planilha.xlsx", b"x"), 422),
    ],
)
def test_arquivos_invalidos_nao_entram(api, arquivo, status):
    cliente, pasta = api
    r = cliente.post("/api/documents", files={"file": arquivo})
    assert r.status_code == status, r.text
    assert not (pasta / arquivo[0]).exists()
    assert arquivo[0] not in {d["name"] for d in cliente.get("/api/documents").json()}


def test_remover_apaga_do_neo4j_e_da_pasta(api, driver):
    cliente, pasta = api
    doc = cliente.post(
        "/api/documents", files={"file": ("temporario.csv", b"a,b\nremover,isto\n")}
    ).json()

    assert cliente.delete(f"/api/documents/{doc['id']}").status_code == 204

    assert textos_dos_chunks(driver, doc["id"]) == []
    assert not (pasta / "temporario.csv").exists()
    assert doc["id"] not in {d["id"] for d in cliente.get("/api/documents").json()}
    assert cliente.delete(f"/api/documents/{doc['id']}").status_code == 404
