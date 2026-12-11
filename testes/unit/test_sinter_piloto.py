"""Base piloto com falhas (leiaute do Sinter): cada caso do gabarito precisa ser detectado.

A base tem 40 imoveis: 34 controles e 6 casos com uma falha inserida
(5 cadastrais e 1 de mapa). O resultado esperado e o do mockup:
"40 imoveis, 5 pendencias cadastrais, 1 alerta de mapa".
"""

import csv
from pathlib import Path

import pytest

from backend.sinter.importacao import normalizar_coluna
from backend.sinter.regras import ConjuntoRegras
from backend.sinter.servico import ArquivoRecebido, ServicoSinter
from testes.unit.sinter_falsos import RepositorioMemoria

PILOTO = Path(__file__).resolve().parent.parent / "dados" / "sinter_piloto"
REGRA_ESPERADA = {
    "CEP_AUSENTE": ("CEP-001", "CEP ausente"),
    "CEP_FORMATO": ("CEP-001", "CEP inválido"),
    "BAIRRO_AUSENTE": ("BAIRRO-001", "Bairro ausente"),
    "AREA_CONSTRUIDA_INDEVIDA": ("TERR-002", "Imóvel territorial com área construída preenchida"),
    "AREA_CONSTRUIDA_AUSENTE": ("PRED-001", "Área construída ausente"),
    "POLIGONO_AUSENTE": ("GEO-001", "Lote sem geometria"),
}


@pytest.fixture(scope="module")
def resultado():
    servico = ServicoSinter(RepositorioMemoria(), ConjuntoRegras.carregar())
    resumo = servico.importar(
        ArquivoRecebido("imoveis.csv", (PILOTO / "imoveis.csv").read_bytes()),
        ArquivoRecebido("lotes.geojson", (PILOTO / "lotes.geojson").read_bytes()),
    )
    return servico.listar(resumo["id"])


def gabarito():
    with (PILOTO / "gabarito.csv").open(encoding="utf-8-sig") as arquivo:
        return list(csv.DictReader(arquivo))


def test_contadores_iguais_ao_mockup(resultado):
    c = resultado["contadores"]
    assert (c["imoveis"], c["lotes"]) == (40, 39)
    assert c["pendencias_cadastrais"] == 5 and c["alertas_mapa"] == 1
    assert (c["status_pendente"], c["status_alerta"], c["status_passou"]) == (5, 1, 34)


@pytest.mark.parametrize("caso", gabarito(), ids=lambda c: c["resultado_esperado"])
def test_cada_caso_do_gabarito_e_detectado(resultado, caso):
    imovel = next(
        i for i in resultado["imoveis"] if i["identificador"] == caso["inscricaoImobiliaria"]
    )
    regra, mensagem = REGRA_ESPERADA[caso["resultado_esperado"]]
    bloqueantes = [
        (p["id"], p["mensagem"]) for p in imovel["pendencias"] if p["severidade"] != "aviso"
    ]
    assert bloqueantes == [(regra, mensagem)]
    assert imovel["resumo"] == mensagem


def test_controles_passam_nas_regras_testadas(resultado):
    casos = {c["inscricaoImobiliaria"] for c in gabarito()}
    controles = [i for i in resultado["imoveis"] if i["identificador"] not in casos]
    assert len(controles) == 34
    assert all(i["status"] == "passou" for i in controles)
    assert resultado["importacao"]["nao_verificados"] == []


def test_tipo_do_leiaute_sinter_dispensa_o_de_para(resultado):
    unidade = next(i for i in resultado["imoveis"] if i["identificador"] == "01.07.0032.0257.001")
    assert unidade["enquadramento"]["tipo_imovel_sinter"] == 2
    assert unidade["enquadramento"]["natureza"] == "predial"


def test_imovel_sem_poligono_continua_na_lista(resultado):
    sem_lote = next(i for i in resultado["imoveis"] if i["identificador"] == "01.06.0017.0541.001")
    assert sem_lote["mapa"]["tem_geometria"] is False and sem_lote["status"] == "alerta"


@pytest.mark.parametrize(
    ("original", "normalizado"),
    [
        ("inscricaoImobiliaria", "inscricao_imobiliaria"),
        ("Inscrição Imobiliária", "inscricao_imobiliaria"),
        ("inscricao_imobiliaria", "inscricao_imobiliaria"),
        ("tpArquitetonico", "tipo_arquitetonico"),
        ("temBairro", "tem_bairro"),
        (" CEP ", "cep"),
        ("tipoImovel", "tipo_imovel"),
    ],
)
def test_normalizar_coluna(original, normalizado):
    assert normalizar_coluna(original) == normalizado
