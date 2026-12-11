"""Testes unitarios do GerenciadorDocumentos com pipeline e repositorio falsos."""

import hashlib
from pathlib import Path

import pytest

from backend.ingestao.documentos import (
    ArquivoGrande,
    ArquivoInvalido,
    ConfigDocumentos,
    DocumentoNaoEncontrado,
    GerenciadorDocumentos,
    LimiteDocumentos,
    ServicoIndisponivel,
    nome_seguro,
)
from backend.ingestao.leitores import ErroLeitura
from backend.ingestao.pipeline import ResultadoIngestao
from dados.modelos import DocumentoArmazenado


class RepoFalso:
    def __init__(self):
        self.docs = {}

    def listar(self):
        return list(self.docs.values())

    def obter(self, documento_id):
        return self.docs.get(documento_id)

    def remover(self, documento_id=None, caminho=None):
        alvo = [d for d in self.docs.values() if d.id == documento_id or d.caminho == caminho]
        for d in alvo:
            del self.docs[d.id]
        return len(alvo)


class PipelineFalso:
    """Imita a ingestao: id = sha256 do conteudo; 'vazio' se o arquivo so tiver espacos."""

    def __init__(self, repo, erro=None):
        self.repo, self.erro = repo, erro
        self.arquivos = []

    def ingerir_arquivo(self, caminho, forcar=False):
        caminho = Path(caminho)
        self.arquivos.append(caminho.name)
        if self.erro:
            raise self.erro
        conteudo = caminho.read_bytes()
        doc_id = hashlib.sha256(conteudo).hexdigest()
        posix = caminho.resolve().as_posix()
        if not conteudo.strip():
            return ResultadoIngestao(posix, "vazio", doc_id)
        if doc_id in self.repo.docs:
            return ResultadoIngestao(posix, "ignorado", doc_id)
        self.repo.remover(caminho=posix)
        self.repo.docs[doc_id] = DocumentoArmazenado(
            doc_id, posix, caminho.name, 2, len(conteudo), "2026-12-11T10:00:00Z"
        )
        return ResultadoIngestao(posix, "ingerido", doc_id, 2, 100)


@pytest.fixture
def ger(tmp_path):
    repo = RepoFalso()
    pipeline = PipelineFalso(repo)
    config = ConfigDocumentos(pasta=tmp_path / "docs", max_documentos=3, max_bytes=1000)
    return GerenciadorDocumentos(pipeline, repo, config), repo, pipeline, config.pasta


# ------------------------------------------------------------------ nome_seguro


@pytest.mark.parametrize(
    "entrada, esperado",
    [
        ("relatório final.pdf", "relatório final.pdf"),
        ("../../etc/passwd.csv", "passwd.csv"),
        ("C:\\Users\\x\\planilha.CSV", "planilha.csv"),
        ("..oculto.docx", "oculto.docx"),
        ("a<b>c|d?.pdf", "a_b_c_d_.pdf"),
        ("CON.pdf", "_CON.pdf"),
        ("x" * 300 + ".pdf", "x" * 146 + ".pdf"),
    ],
)
def test_nome_seguro(entrada, esperado):
    assert nome_seguro(entrada) == esperado


@pytest.mark.parametrize("nome", ["planilha.xlsx", "script.exe", "sem_extensao", ".pdf", ""])
def test_nome_seguro_rejeita(nome):
    with pytest.raises(ArquivoInvalido):
        nome_seguro(nome)


# ------------------------------------------------------------------------ enviar


def test_enviar_guarda_arquivo_ingere_e_devolve_resumo(ger):
    g, repo, pipeline, pasta = ger
    r = g.enviar("manual.pdf", b"conteudo do manual")

    assert r.novo
    assert (pasta / "manual.pdf").read_bytes() == b"conteudo do manual"
    assert pipeline.arquivos == ["manual.pdf"]
    assert (r.documento.nome, r.documento.tamanho_bytes, r.documento.n_chunks) == (
        "manual.pdf",
        18,
        2,
    )
    assert r.documento.ingerido_em == "2026-12-11T10:00:00Z"
    assert [d.nome for d in g.listar()] == ["manual.pdf"]


def test_mesmo_nome_substitui_a_versao_anterior(ger):
    g, repo, _, pasta = ger
    antigo = g.enviar("a.csv", b"versao 1").documento.id
    novo = g.enviar("a.csv", b"versao 2").documento.id

    assert antigo != novo and list(repo.docs) == [novo]
    assert (pasta / "a.csv").read_bytes() == b"versao 2"
    assert not list(pasta.glob("*.reserva"))


def test_mesmo_conteudo_com_outro_nome_nao_duplica(ger):
    g, repo, _, pasta = ger
    primeiro = g.enviar("a.pdf", b"igual").documento
    segundo = g.enviar("b.pdf", b"igual")

    assert not segundo.novo and segundo.documento.id == primeiro.id
    assert segundo.documento.nome == "a.pdf"
    assert sorted(p.name for p in pasta.iterdir()) == ["a.pdf"]
    assert len(repo.docs) == 1


def test_reenviar_o_mesmo_arquivo_nao_e_novo(ger):
    g, _, _, pasta = ger
    g.enviar("a.pdf", b"igual")
    r = g.enviar("a.pdf", b"igual")
    assert not r.novo and (pasta / "a.pdf").exists()


def test_limite_de_documentos(ger):
    g, *_ = ger
    for i in range(3):
        g.enviar(f"d{i}.pdf", f"conteudo {i}".encode())
    with pytest.raises(LimiteDocumentos, match="3 documentos"):
        g.enviar("d3.pdf", b"novo")
    g.enviar("d0.pdf", b"substituicao e permitida")  # mesmo nome nao conta como novo


def test_arquivo_grande_e_vazio(ger):
    g, *_ = ger
    with pytest.raises(ArquivoGrande):
        g.enviar("a.pdf", b"x" * 1001)
    with pytest.raises(ArquivoInvalido, match="vazio"):
        g.enviar("a.pdf", b"")


def test_sem_texto_extraivel_nao_deixa_arquivo(ger):
    g, repo, _, pasta = ger
    with pytest.raises(ArquivoInvalido, match="Nenhum texto"):
        g.enviar("escaneado.pdf", b"   ")
    assert not (pasta / "escaneado.pdf").exists() and repo.docs == {}


@pytest.mark.parametrize(
    "erro, tipo",
    [
        (ErroLeitura("PDF invalido"), ArquivoInvalido),
        (UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid"), ArquivoInvalido),
        (RuntimeError("embedding fora"), ServicoIndisponivel),
    ],
)
def test_falha_na_ingestao_restaura_a_pasta(tmp_path, erro, tipo):
    repo = RepoFalso()
    pasta = tmp_path / "docs"
    pasta.mkdir()
    (pasta / "a.pdf").write_bytes(b"versao boa")
    g = GerenciadorDocumentos(PipelineFalso(repo, erro=erro), repo, ConfigDocumentos(pasta=pasta))

    with pytest.raises(tipo):
        g.enviar("a.pdf", b"versao nova")

    assert (pasta / "a.pdf").read_bytes() == b"versao boa"
    assert sorted(p.name for p in pasta.iterdir()) == ["a.pdf"]


# ------------------------------------------------------------------------ remover


def test_remover_apaga_banco_e_arquivo(ger):
    g, repo, _, pasta = ger
    doc = g.enviar("a.pdf", b"conteudo").documento
    g.remover(doc.id)
    assert repo.docs == {} and not (pasta / "a.pdf").exists()


def test_remover_nao_apaga_arquivo_fora_da_pasta(ger, tmp_path):
    g, repo, _, _ = ger
    externo = tmp_path / "externo.md"
    externo.write_text("x", encoding="utf-8")
    repo.docs["ext"] = DocumentoArmazenado(
        "ext", externo.resolve().as_posix(), "externo.md", 1, 1, None
    )

    g.remover("ext")

    assert "ext" not in repo.docs and externo.exists()


def test_remover_inexistente(ger):
    g, *_ = ger
    with pytest.raises(DocumentoNaoEncontrado):
        g.remover("nao-existe")


def test_listar_sem_arquivo_no_disco_tem_tamanho_none(ger):
    g, repo, _, _ = ger
    repo.docs["x"] = DocumentoArmazenado("x", "/nao/existe.pdf", "existe.pdf", 1, 1, None)
    assert g.listar()[0].tamanho_bytes is None


def test_config_documentos_do_ambiente(monkeypatch, tmp_path):
    monkeypatch.setenv("DOCUMENTOS_DIR", str(tmp_path))
    monkeypatch.setenv("DOCUMENTOS_MAX", "5")
    monkeypatch.setenv("DOCUMENTOS_MAX_MB", "2")
    cfg = ConfigDocumentos.do_ambiente()
    assert (cfg.pasta, cfg.max_documentos, cfg.max_bytes) == (tmp_path, 5, 2 * 1024 * 1024)
