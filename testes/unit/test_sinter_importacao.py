"""Testes da importacao com as bases do piloto (original e de teste)."""

import csv
import io
import json
import zipfile
from pathlib import Path

import pytest

from backend.sinter.importacoes import ErroCorrecao, corrigir, criar_importacao
from backend.sinter.leitura import ErroImportacao, ler_lotes

DADOS = Path(__file__).resolve().parent.parent / "dados"
ORIGINAL = DADOS / "Base_piloto_Sinter_SC.zip"
TESTE = DADOS / "Base_piloto_Sinter_SC_Falhas.zip"


def ler_zip(caminho, nome):
    with zipfile.ZipFile(caminho) as z:
        return z.read(nome)


def importar(caminho):
    return criar_importacao(
        "imoveis.csv",
        ler_zip(caminho, "imoveis.csv"),
        "lotes.geojson",
        ler_zip(caminho, "lotes.geojson"),
    )


def test_base_original_sem_pendencias():
    imp = importar(ORIGINAL)
    assert imp.resumo() == {
        "imoveis": 40,
        "poligonos": 40,
        "pendencias_cadastrais": 0,
        "alertas_mapa": 0,
        "imoveis_com_pendencia": 0,
        "aprovados": 40,
    }


def test_base_de_teste_confere_com_o_gabarito():
    imp = importar(TESTE)
    assert imp.resumo() == {
        "imoveis": 40,
        "poligonos": 39,
        "pendencias_cadastrais": 5,
        "alertas_mapa": 1,
        "imoveis_com_pendencia": 6,
        "aprovados": 34,
    }
    # O gabarito so entra aqui, para conferir o resultado.
    gabarito = csv.DictReader(io.StringIO(ler_zip(TESTE, "gabarito.csv").decode("utf-8-sig")))
    esperado = {(g["inscricaoImobiliaria"], g["resultado_esperado"]) for g in gabarito}
    achado = {(i.chave, p.codigo) for i in imp.imoveis.values() for p in i.pendencias}
    assert achado == esperado


def test_identificadores_preservados_como_texto():
    imp = importar(ORIGINAL)
    casa = imp.imoveis["01.07.0032.0257.001"]
    assert casa.geolot == "01.07.0032.0257"
    assert casa.valores["cep"] == "89280568"
    assert casa.valores["areaTerreno"] == "4853.0"


def test_imovel_sem_poligono_continua_na_lista():
    imp = importar(TESTE)
    imovel = imp.imoveis["01.06.0017.0541.001"]
    assert imovel.status == "alerta"
    assert imovel.resumo == "Lote sem geometria"
    assert "01.06.0017.0541" not in imp.lotes


def test_correcao_do_cep_registra_antes_e_depois_e_revalida():
    imp = importar(TESTE)
    alteracao = corrigir(imp, "01.13.0013.1803", "cep", " 89289-613 ")
    imovel = imp.imoveis["01.13.0013.1803"]
    assert (alteracao.antes, alteracao.depois) == (None, "89289613")
    assert imovel.historico == [alteracao]
    assert imovel.status == "ok"
    assert imovel.resumo == "Passou nas regras testadas"
    assert imp.resumo()["pendencias_cadastrais"] == 4


def test_correcao_que_esvazia_o_campo():
    imp = importar(TESTE)
    corrigir(imp, "01.03.0058.0282", "areaConstruida", None)
    assert imp.imoveis["01.03.0058.0282"].status == "ok"


def test_campo_de_identificacao_nao_e_editavel():
    imp = importar(TESTE)
    with pytest.raises(ErroCorrecao):
        corrigir(imp, "01.13.0013.1803", "inscricaoImobiliaria", "x")


def test_gabarito_nao_entra_na_importacao():
    with pytest.raises(ErroImportacao, match="gabarito"):
        criar_importacao(
            "gabarito.csv",
            ler_zip(TESTE, "gabarito.csv"),
            "lotes.geojson",
            ler_zip(TESTE, "lotes.geojson"),
        )


def test_cabecalho_diferente_e_recusado():
    with pytest.raises(ErroImportacao, match="Cabeçalho"):
        criar_importacao("x.csv", b"a,b\n1,2\n", "lotes.geojson", ler_zip(TESTE, "lotes.geojson"))


def test_varias_inscricoes_no_mesmo_lote():
    csv_original = ler_zip(ORIGINAL, "imoveis.csv").decode("utf-8-sig")
    linha = next(x for x in csv_original.splitlines() if x.startswith("01.07.0032.0257,"))
    segunda = linha.replace("01.07.0032.0257.001", "01.07.0032.0257.002")
    conteudo = (csv_original.rstrip("\n") + "\n" + segunda + "\n").encode("utf-8")
    imp = criar_importacao(
        "imoveis.csv", conteudo, "lotes.geojson", ler_zip(ORIGINAL, "lotes.geojson")
    )
    mesmo_lote = [i.chave for i in imp.imoveis.values() if i.geolot == "01.07.0032.0257"]
    assert mesmo_lote == ["01.07.0032.0257.001", "01.07.0032.0257.002"]
    assert imp.resumo()["pendencias_cadastrais"] == 0


def test_geometrias_invalidas_viram_alerta():
    gravata = [[[0, 0], [1, 1], [1, 0], [0, 1], [0, 0]]]
    colecao = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"geolot": "A"},
                "geometry": {"type": "Polygon", "coordinates": gravata},
            },
            {
                "type": "Feature",
                "properties": {"geolot": "B"},
                "geometry": {"type": "Point", "coordinates": [0, 0]},
            },
            {"type": "Feature", "properties": {"geolot": "C"}, "geometry": None},
        ],
    }
    lotes = ler_lotes(json.dumps(colecao).encode())
    assert not any(lote.valido for lote in lotes.values())
    assert "Point" in lotes["B"].erro
