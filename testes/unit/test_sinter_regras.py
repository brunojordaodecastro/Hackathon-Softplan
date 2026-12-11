"""Testes das regras de pre-validacao do piloto Sinter."""

import pytest

from backend.sinter.leitura import Lote
from backend.sinter.regras import validar_imovel

LOTE_OK = Lote(geolot="01.01.0001.0001", geometria={}, ponto=(-49.4, -26.2), erro=None)

TERRENO = {
    "geolot": "01.01.0001.0001",
    "codigo_cadastro": "1",
    "inscricaoImobiliaria": "01.01.0001.0001",
    "tipoImovel": "1",
    "areaTerreno": "360.0",
    "temBairro": "true",
    "tipoLogradouro": "250",
    "nomeLogradouro": "IMIGRANTE HENRIQUE HUBNER",
    "bairro": "ALPINO",
    "cep": "89286727",
    "tpArquitetonico": None,
    "destinacaoImovel": None,
    "areaConstruida": None,
}

CASA = {
    **TERRENO,
    "inscricaoImobiliaria": "01.01.0001.0001.001",
    "tipoImovel": "2",
    "tpArquitetonico": "1",
    "destinacaoImovel": "1",
    "areaConstruida": "133.57",
}


def codigos(valores, lote=LOTE_OK, **kwargs):
    return [p.codigo for p in validar_imovel(valores, lote, **kwargs)]


def test_registros_corretos_passam():
    assert codigos(TERRENO) == []
    assert codigos(CASA) == []


@pytest.mark.parametrize(
    ("cep", "esperado"),
    [(None, "CEP_AUSENTE"), ("12345", "CEP_FORMATO"), ("89289-613", "CEP_FORMATO")],
)
def test_cep_distingue_ausencia_de_formato(cep, esperado):
    assert codigos({**TERRENO, "cep": cep}) == [esperado]


def test_cep_ausente_nao_sugere_valor_e_pede_conferencia():
    (pendencia,) = validar_imovel({**TERRENO, "cep": None}, LOTE_OK)
    assert pendencia.valor is None
    assert pendencia.resumo == "CEP ausente"
    assert "cadastro municipal" in pendencia.acao
    assert pendencia.correcao == "valor"


def test_bairro_obrigatorio_so_quando_tem_bairro():
    assert codigos({**TERRENO, "bairro": None}) == ["BAIRRO_AUSENTE"]
    assert codigos({**TERRENO, "bairro": None, "temBairro": "false"}) == []


def test_booleano_e_interpretado_explicitamente():
    assert codigos({**TERRENO, "temBairro": "sim"}) == ["TEM_BAIRRO_INVALIDO"]
    assert codigos({**TERRENO, "temBairro": None}) == ["TEM_BAIRRO_AUSENTE"]


def test_territorial_nao_informa_campos_de_edificacao():
    pendencias = validar_imovel(
        {**TERRENO, "areaConstruida": "12.5", "tpArquitetonico": "1"}, LOTE_OK
    )
    assert [p.codigo for p in pendencias] == [
        "AREA_CONSTRUIDA_INDEVIDA",
        "TP_ARQUITETONICO_INDEVIDO",
    ]
    assert {p.correcao for p in pendencias} == {"remover"}


@pytest.mark.parametrize(
    ("campo", "esperado"),
    [
        ("areaConstruida", "AREA_CONSTRUIDA_AUSENTE"),
        ("tpArquitetonico", "TP_ARQUITETONICO_AUSENTE"),
        ("destinacaoImovel", "DESTINACAO_AUSENTE"),
    ],
)
def test_predial_exige_campos_de_edificacao(campo, esperado):
    assert codigos({**CASA, campo: None}) == [esperado]


def test_codigos_fora_dos_dominios_oficiais():
    assert codigos({**TERRENO, "tipoLogradouro": "999"}) == ["TIPO_LOGRADOURO_INVALIDO"]
    assert codigos({**TERRENO, "tipoImovel": "7"}) == ["TIPO_IMOVEL_INVALIDO"]
    assert codigos({**CASA, "tpArquitetonico": "12"}) == ["TP_ARQUITETONICO_INVALIDO"]
    assert codigos({**CASA, "destinacaoImovel": "18"}) == ["DESTINACAO_INVALIDA"]
    assert codigos({**TERRENO, "areaTerreno": "0"}) == ["AREA_TERRENO_INVALIDA"]


def test_alertas_de_mapa_nao_sao_pendencia_cadastral():
    (sem_poligono,) = validar_imovel(TERRENO, None)
    assert (sem_poligono.codigo, sem_poligono.tipo) == ("POLIGONO_AUSENTE", "mapa")
    assert sem_poligono.resumo == "Lote sem geometria"
    invalido = Lote(geolot=TERRENO["geolot"], geometria=None, ponto=None, erro="geometria vazia")
    assert codigos(TERRENO, invalido) == ["GEOMETRIA_INVALIDA"]


def test_inscricao_repetida():
    assert codigos(TERRENO, inscricao_repetida=True) == ["INSCRICAO_DUPLICADA"]
