"""Testes do geoprocessamento dos lotes (Shapely + pyproj)."""

import json

import pytest

from backend.sinter.geo import ErroGeoJSON, analisar_geometria, ler_geojson, validar_geo
from backend.sinter.regras import ConjuntoRegras
from testes.unit.sinter_falsos import ler_amostra

QUADRADO = {
    "type": "Polygon",
    "coordinates": [
        [
            [-49.38, -26.25],
            [-49.379, -26.25],
            [-49.379, -26.249],
            [-49.38, -26.249],
            [-49.38, -26.25],
        ]
    ],
}


@pytest.fixture(scope="module")
def regras():
    return ConjuntoRegras.carregar()


def test_amostra_tem_dez_poligonos_validos_com_area_em_metros():
    lotes, avisos = ler_geojson(ler_amostra("lotes.geojson"))
    assert avisos == [] and len(lotes) == 10
    lote = lotes["01.02.0018.0545"]
    assert lote.valida and lote.tipo == "Polygon"
    assert lote.area_m2 == pytest.approx(371.0, rel=0.01)  # area_sig_ da prefeitura
    oeste, sul, leste, norte = lote.bbox
    assert -49.5 < oeste < leste < -49.2 and -26.4 < sul < norte < -26.1
    assert oeste <= lote.centro[0] <= leste and sul <= lote.centro[1] <= norte


def test_multipolygon_e_aceito():
    multi = {"type": "MultiPolygon", "coordinates": [QUADRADO["coordinates"]]}
    assert analisar_geometria("x", multi).valida


@pytest.mark.parametrize(
    ("geometria", "problema"),
    [
        (None, "vazia"),
        ({"type": "Polygon", "coordinates": []}, "vazia"),
        ({"type": "Point", "coordinates": [-49.38, -26.25]}, "tipo"),
        (
            {
                "type": "Polygon",
                "coordinates": [
                    [
                        [-49.38, -26.25],
                        [-49.379, -26.249],
                        [-49.379, -26.25],
                        [-49.38, -26.249],
                        [-49.38, -26.25],
                    ]
                ],
            },
            "invalida",
        ),
        (
            {"type": "Polygon", "coordinates": [[[500, 500], [501, 500], [501, 501], [500, 500]]]},
            "invalida",
        ),
    ],
)
def test_geometria_vazia_invalida_ou_de_outro_tipo(geometria, problema):
    lote = analisar_geometria("x", geometria)
    assert not lote.valida and lote.problema == problema and lote.area_m2 is None


def test_poligono_autointersectado_ainda_tem_extensao_para_o_mapa():
    gravata = {
        "type": "Polygon",
        "coordinates": [
            [
                [-49.38, -26.25],
                [-49.379, -26.249],
                [-49.379, -26.25],
                [-49.38, -26.249],
                [-49.38, -26.25],
            ]
        ],
    }
    lote = analisar_geometria("x", gravata)
    assert lote.bbox is not None and "Self-intersection" in lote.detalhe


def test_alertas_de_vinculo_geometria_e_area(regras):
    campos = {"geolot": "x", "area_terreno": "100"}
    assert [p.id for p in validar_geo(campos, None, regras)] == ["GEO-001"]
    invalido = analisar_geometria("x", {"type": "Point", "coordinates": [-49.38, -26.25]})
    alerta = validar_geo(campos, invalido, regras)[0]
    assert alerta.id == "GEO-002" and alerta.mensagem == "Geometria do lote não é polígono"
    quadrado = analisar_geometria("x", QUADRADO)  # ~ 100 m x 111 m
    divergente = validar_geo(campos, quadrado, regras)
    # Area SIG e area cadastral sao campos distintos: a diferenca e aviso, nao bloqueia.
    assert [p.id for p in divergente] == ["GEO-003"] and divergente[0].severidade == "aviso"
    proximo = {"geolot": "x", "area_terreno": f"{quadrado.area_m2 * 1.05:.2f}"}
    assert validar_geo(proximo, quadrado, regras) == []


def test_geolot_repetido_e_feature_sem_geolot_viram_avisos():
    colecao = {
        "type": "FeatureCollection",
        "features": [
            {"type": "Feature", "properties": {"geolot": "a"}, "geometry": QUADRADO},
            {"type": "Feature", "properties": {"geolot": "a"}, "geometry": QUADRADO},
            {"type": "Feature", "properties": {}, "geometry": QUADRADO},
        ],
    }
    lotes, avisos = ler_geojson(json.dumps(colecao).encode())
    assert list(lotes) == ["a"] and len(avisos) == 2


@pytest.mark.parametrize(
    "dados",
    [
        b"nao e json",
        b'{"type": "Feature"}',
        json.dumps(
            {
                "type": "FeatureCollection",
                "features": [],
                "crs": {"type": "name", "properties": {"name": "EPSG:31982"}},
            }
        ).encode(),
    ],
)
def test_geojson_invalido(dados):
    with pytest.raises(ErroGeoJSON):
        ler_geojson(dados)
