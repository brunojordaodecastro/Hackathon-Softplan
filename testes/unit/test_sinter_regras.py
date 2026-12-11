"""Testes das regras versionadas, do de-para e da leitura do CSV."""

import json
import shutil

import pytest

from backend.sinter.importacao import ErroCadastro, ler_cadastro
from backend.sinter.regras import PASTA_REGRAS, ConjuntoRegras, ErroRegras, validar_cadastro

COLUNAS = [
    "geolot",
    "inscricao_imobiliaria",
    "tipo_cadastro",
    "situacao_cadastral",
    "area_terreno",
    "area_construida",
    "area_total_construida",
]


@pytest.fixture(scope="module")
def regras():
    return ConjuntoRegras.carregar()


def unidade(**alteracoes):
    campos = {
        "geolot": "01.02.0018.0545",
        "inscricao_imobiliaria": "01.02.0018.0545.001",
        "tipo_cadastro": "2",
        "situacao_cadastral": "1",
        "area_terreno": "384.88",
        "area_construida": "426.64",
        "area_total_construida": "426.64",
        "tipo_arquitetonico": "02",
    }
    campos.update(alteracoes)
    return campos


def terreno(**alteracoes):
    campos = unidade(
        inscricao_imobiliaria="01.02.0019.0915",
        tipo_cadastro="1",
        area_terreno="1580.12",
        area_construida="0.0",
        area_total_construida="0.0",
        tipo_arquitetonico="",
    )
    campos.update(alteracoes)
    return campos


def ids(campos, regras, colunas=(*COLUNAS, "tipo_arquitetonico"), duplicada=False):
    _, pendencias, _ = validar_cadastro(campos, colunas, regras, duplicada)
    return [p.id for p in pendencias]


def test_carrega_versao_e_de_para(regras):
    assert regras.versao == "sinter-urbano-recorte-v1"
    assert regras.enquadrar("1").natureza == "territorial"
    assert regras.enquadrar("2").tipo_imovel_sinter == 2
    assert regras.enquadrar("2.0").natureza == "predial"
    assert regras.enquadrar("3").natureza is None
    assert regras.enquadrar("9") is None


def test_unidade_completa_passa(regras):
    assert ids(unidade(), regras) == []


def test_inscricao_vazia(regras):
    _, pendencias, _ = validar_cadastro(unidade(inscricao_imobiliaria=""), COLUNAS, regras)
    p = next(p for p in pendencias if p.id == "INSC-001")
    assert p.campo == "inscricao_imobiliaria" and p.valor_observado == ""
    assert p.severidade == "erro" and "Sinter" in p.fonte.titulo


def test_inscricao_repetida(regras):
    assert "INSC-002" in ids(unidade(), regras, duplicada=True)


@pytest.mark.parametrize(
    ("valor", "mensagem"),
    [
        ("", "Área do terreno ausente"),
        ("abc", "Área do terreno inválida"),
        ("0", "Área do terreno inválida"),
        ("-5", "Área do terreno inválida"),
        ("10.12345", "Área do terreno inválida"),
        ("1234567890123", "Área do terreno inválida"),
    ],
)
def test_area_do_terreno_ausente_ou_invalida(regras, valor, mensagem):
    _, pendencias, _ = validar_cadastro(unidade(area_terreno=valor), COLUNAS, regras)
    p = next(p for p in pendencias if p.id == "TERR-001")
    assert p.mensagem == mensagem and p.valor_observado == valor


def test_area_com_virgula_decimal_e_aceita(regras):
    assert "TERR-001" not in ids(unidade(area_terreno="384,88"), regras)


@pytest.mark.parametrize("valor", ["", "0.0"])
def test_predial_exige_area_construida(regras, valor):
    assert "PRED-001" in ids(unidade(area_construida=valor), regras)


def test_predial_sem_coluna_de_tipo_arquitetonico_e_pendencia_real(regras):
    _, pendencias, _ = validar_cadastro(unidade(), COLUNAS, regras)
    p = next(p for p in pendencias if p.id == "PRED-002")
    assert p.valor_observado is None and p.campo_sinter == "tpArquitetonico"


@pytest.mark.parametrize(("valor", "esperado"), [("2", False), ("02", False), ("99", True)])
def test_tipo_arquitetonico_no_dominio(regras, valor, esperado):
    assert ("PRED-002" in ids(unidade(tipo_arquitetonico=valor), regras)) is esperado


def test_territorial_sem_area_construida_passa(regras):
    assert ids(terreno(), regras) == []


def test_territorial_com_area_ou_tipo_arquitetonico_preenchidos(regras):
    assert ids(terreno(area_construida="12"), regras) == ["TERR-002"]
    assert ids(terreno(tipo_arquitetonico="01"), regras) == ["TERR-003"]


def test_terreno_com_area_total_no_lote_gera_so_aviso(regras):
    _, pendencias, _ = validar_cadastro(terreno(area_total_construida="2310.06"), COLUNAS, regras)
    assert [(p.id, p.severidade) for p in pendencias] == [("TERR-004", "aviso")]


def test_tipo_sem_de_para_nao_aplica_regras_condicionais(regras):
    campos = unidade(tipo_cadastro="3", area_construida="")
    assert ids(campos, regras) == ["DOM-001"]


def test_cep_so_e_verificado_quando_a_coluna_existe(regras):
    _, _, nao_verificados = validar_cadastro(unidade(), COLUNAS, regras)
    assert "cep" in nao_verificados and "nome_logradouro" in nao_verificados
    colunas = (*COLUNAS, "tipo_arquitetonico", "cep")
    assert "CEP-001" in ids(unidade(cep=""), regras, colunas)
    assert "CEP-001" in ids(unidade(cep="89280-000"), regras, colunas)
    assert "CEP-001" not in ids(unidade(cep="89280000"), regras, colunas)


def test_de_para_para_tipo_fora_do_dominio_do_sinter_e_rejeitado(tmp_path):
    shutil.copytree(PASTA_REGRAS, tmp_path / "r")
    arquivo = tmp_path / "r" / "dominio_municipal.json"
    dados = json.loads(arquivo.read_text(encoding="utf-8"))
    dados["de_para"]["valores"]["2"]["tipo_imovel_sinter"] = 7
    arquivo.write_text(json.dumps(dados), encoding="utf-8")
    with pytest.raises(ErroRegras, match="fora do dominio"):
        ConjuntoRegras.carregar(tmp_path / "r")


def test_csv_preserva_texto_e_marca_repetidas():
    dados = (
        b"geolot;inscricao_imobiliaria;tipo_cadastro\n"
        b"01.02.0019.0915;01.02.0019.0915;1\n"
        b"01.02.0019.0915;01.02.0019.0915;1\n"
        b"00.00.0000.0001;;2\n"
    )
    colunas, linhas, _ = ler_cadastro(dados)
    assert colunas == ["geolot", "inscricao_imobiliaria", "tipo_cadastro"]
    assert [x.identificador for x in linhas] == ["01.02.0019.0915", "linha-3", "linha-4"]
    assert [x.duplicada for x in linhas] == [False, True, False]
    assert linhas[2].campos["geolot"] == "00.00.0000.0001"


@pytest.mark.parametrize(
    "dados",
    [b"", b"geolot,tipo_cadastro\n1,1\n", b"geolot,inscricao_imobiliaria,tipo_cadastro,status\n"],
)
def test_csv_invalido(dados):
    with pytest.raises(ErroCadastro):
        ler_cadastro(dados)
