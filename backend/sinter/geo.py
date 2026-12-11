"""Geoprocessamento dos lotes: leitura do GeoJSON, checagem da geometria e areas.

As coordenadas chegam em EPSG:4326 (lon, lat). A area do poligono e
calculada depois de reprojetar para um sistema em metros (por padrao
SIRGAS 2000 / UTM 22S, EPSG:31982) e comparada com a area cadastral do
terreno; a diferenca vira alerta, nunca correcao automatica.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from functools import cache
from typing import Any

import numpy as np
import shapely
from pyproj import Transformer
from shapely.geometry import shape
from shapely.validation import explain_validity

from backend.sinter.regras import ConjuntoRegras, Pendencia, criar_pendencia, interpretar_numero

TIPOS_ACEITOS = ("Polygon", "MultiPolygon")
CRS_ACEITOS = ("EPSG:4326", "EPSG::4326", "CRS84", "CRS:84")


class ErroGeoJSON(ValueError):
    """O arquivo nao e um FeatureCollection GeoJSON utilizavel."""


@dataclass(frozen=True)
class LoteGeo:
    """Poligono de um lote, ja verificado.

    Attributes
    ----------
    geolot : str
        Identificador do lote na base municipal, como texto.
    geometria : dict or None
        Geometria GeoJSON original; ``None`` quando ausente.
    tipo : str or None
        Tipo da geometria (``Polygon``, ``MultiPolygon``...).
    valida : bool
        ``True`` se for Polygon/MultiPolygon nao vazio e valido.
    problema : str or None
        ``vazia``, ``invalida`` ou ``tipo`` quando ``valida`` e ``False``.
    detalhe : str
        Explicacao do problema (por exemplo, o ponto de autointersecao).
    bbox : tuple of float or None
        Extensao ``(oeste, sul, leste, norte)`` em graus.
    centro : tuple of float or None
        Ponto interno ``(lon, lat)``, usado no indice espacial.
    area_m2 : float or None
        Area no sistema metrico; ``None`` se a geometria nao for valida.
    propriedades : dict of str to str
        Demais propriedades da feature, como texto.
    """

    geolot: str
    geometria: dict[str, Any] | None
    tipo: str | None
    valida: bool
    problema: str | None = None
    detalhe: str = ""
    bbox: tuple[float, float, float, float] | None = None
    centro: tuple[float, float] | None = None
    area_m2: float | None = None
    propriedades: dict[str, str] = field(default_factory=dict)

    def mapa(self) -> dict[str, object]:
        """Referencia ao mapa para a API.

        Returns
        -------
        dict
            ``geolot``, ``bbox``, ``centro``, ``tem_geometria`` e ``area_m2``.
        """
        return {
            "geolot": self.geolot,
            "bbox": list(self.bbox) if self.bbox else None,
            "centro": list(self.centro) if self.centro else None,
            "tem_geometria": self.geometria is not None and self.problema != "vazia",
            "valida": self.valida,
            "area_m2": round(self.area_m2, 2) if self.area_m2 is not None else None,
        }


def ler_geojson(
    dados: bytes, crs_metrico: str = "EPSG:31982"
) -> tuple[dict[str, LoteGeo], list[str]]:
    """Le um FeatureCollection e analisa cada lote.

    Parameters
    ----------
    dados : bytes
        Conteudo do arquivo ``.geojson``.
    crs_metrico : str, optional
        Sistema em metros para calcular a area.

    Returns
    -------
    tuple
        ``(lotes, avisos)``: lotes por ``geolot`` e avisos de importacao
        (feature sem geolot, geolot repetido).

    Raises
    ------
    ErroGeoJSON
        Se o arquivo nao for JSON, nao for FeatureCollection ou declarar um
        CRS diferente de EPSG:4326.
    """
    try:
        bruto = json.loads(dados.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as erro:
        raise ErroGeoJSON(f"GeoJSON ilegivel: {erro}") from erro
    if not isinstance(bruto, dict) or bruto.get("type") != "FeatureCollection":
        raise ErroGeoJSON("O GeoJSON precisa ser um FeatureCollection")
    crs = _nome_crs(bruto.get("crs"))
    if crs and not any(crs.upper().endswith(a) for a in CRS_ACEITOS):
        raise ErroGeoJSON(f"CRS {crs} nao suportado; envie as coordenadas em EPSG:4326")
    features = bruto.get("features")
    if not isinstance(features, list):
        raise ErroGeoJSON("O FeatureCollection nao tem a lista 'features'")

    lotes: dict[str, LoteGeo] = {}
    avisos: list[str] = []
    for posicao, feature in enumerate(features, start=1):
        if not isinstance(feature, dict):
            avisos.append(f"Feature {posicao} ignorada: nao e um objeto")
            continue
        propriedades = feature.get("properties") or {}
        geolot = propriedades.get("geolot") if isinstance(propriedades, dict) else None
        if geolot is None or not str(geolot).strip():
            avisos.append(f"Feature {posicao} ignorada: sem a propriedade geolot")
            continue
        if not isinstance(geolot, str):
            avisos.append(
                f"Feature {posicao}: geolot veio como numero ({geolot}); zeros a esquerda "
                "podem ter sido perdidos"
            )
        geolot = str(geolot).strip()
        if geolot in lotes:
            avisos.append(f"Geolot {geolot} repetido no GeoJSON; mantida a primeira feature")
            continue
        lotes[geolot] = analisar_geometria(
            geolot, feature.get("geometry"), propriedades, crs_metrico
        )
    return lotes, avisos


def analisar_geometria(
    geolot: str,
    geometria: object,
    propriedades: Mapping[str, object] | None = None,
    crs_metrico: str = "EPSG:31982",
) -> LoteGeo:
    """Verifica a geometria de um lote e calcula extensao, centro e area.

    Parameters
    ----------
    geolot : str
        Identificador do lote.
    geometria : object
        Membro ``geometry`` da feature.
    propriedades : Mapping or None, optional
        Propriedades da feature.
    crs_metrico : str, optional
        Sistema em metros para a area.

    Returns
    -------
    LoteGeo
        Lote analisado. Geometria invalida mas nao vazia ainda recebe
        extensao e centro, para o mapa conseguir mostrar o problema.
    """
    props = {
        str(k): "" if v is None else str(v)
        for k, v in (propriedades or {}).items()
        if k != "geolot"
    }
    if not isinstance(geometria, dict) or not geometria.get("coordinates"):
        tipo = geometria.get("type") if isinstance(geometria, dict) else None
        return LoteGeo(
            geolot, None, tipo, False, "vazia", "Feature sem coordenadas", propriedades=props
        )
    tipo = str(geometria.get("type"))
    if tipo not in TIPOS_ACEITOS:
        return LoteGeo(
            geolot, geometria, tipo, False, "tipo", f"Tipo {tipo} nao aceito", propriedades=props
        )
    try:
        forma = shape(geometria)
    except (ValueError, TypeError, AttributeError, IndexError) as erro:
        return LoteGeo(
            geolot,
            geometria,
            tipo,
            False,
            "invalida",
            f"Estrutura invalida: {erro}",
            propriedades=props,
        )
    if forma.is_empty:
        return LoteGeo(
            geolot, geometria, tipo, False, "vazia", "Geometria vazia", propriedades=props
        )

    oeste, sul, leste, norte = (float(v) for v in forma.bounds)
    bbox = (oeste, sul, leste, norte)
    fora = not (-180 <= bbox[0] <= bbox[2] <= 180 and -90 <= bbox[1] <= bbox[3] <= 90)
    if fora or not all(math.isfinite(v) for v in bbox):
        return LoteGeo(
            geolot,
            geometria,
            tipo,
            False,
            "invalida",
            "Coordenadas fora do intervalo de EPSG:4326 (lon, lat)",
            propriedades=props,
        )
    ponto = forma.representative_point() if forma.is_valid else forma.envelope.centroid
    centro = (float(ponto.x), float(ponto.y))
    if not forma.is_valid:
        return LoteGeo(
            geolot,
            geometria,
            tipo,
            False,
            "invalida",
            explain_validity(forma),
            bbox=bbox,
            centro=centro,
            propriedades=props,
        )
    return LoteGeo(
        geolot,
        geometria,
        tipo,
        True,
        None,
        "",
        bbox=bbox,
        centro=centro,
        area_m2=area_em_metros(forma, crs_metrico),
        propriedades=props,
    )


def area_em_metros(forma: shapely.Geometry, crs_metrico: str = "EPSG:31982") -> float:
    """Area de uma geometria em lon/lat, em m², depois de reprojetar.

    Parameters
    ----------
    forma : shapely.Geometry
        Geometria em EPSG:4326.
    crs_metrico : str, optional
        Sistema projetado em metros.

    Returns
    -------
    float
        Area em metros quadrados.
    """
    transformador = _transformador(crs_metrico)

    def reprojetar(coords: np.ndarray) -> np.ndarray:
        """Reprojeta um vetor de coordenadas ``(lon, lat)``.

        Parameters
        ----------
        coords : numpy.ndarray
            Matriz ``n x 2`` em EPSG:4326.

        Returns
        -------
        numpy.ndarray
            Matriz ``n x 2`` no sistema metrico.
        """
        x, y = transformador.transform(coords[:, 0], coords[:, 1])
        return np.column_stack([x, y])

    return float(shapely.transform(forma, reprojetar).area)


def validar_geo(
    campos: Mapping[str, str], lote: LoteGeo | None, regras: ConjuntoRegras
) -> list[Pendencia]:
    """Aplica as regras de mapa a um imovel.

    Parameters
    ----------
    campos : Mapping of str to str
        Valores do imovel (usa ``geolot`` e ``area_terreno``).
    lote : LoteGeo or None
        Lote resolvido pelo geolot; ``None`` quando nao ha poligono.
    regras : ConjuntoRegras
        Regras carregadas.

    Returns
    -------
    list of Pendencia
        Alertas de vinculo ausente, geometria vazia/invalida e diferenca
        de area acima da tolerancia.
    """
    pendencias: list[Pendencia] = []
    geolot = campos.get("geolot")
    for regra in regras.regras:
        if regra.verificacao == "geo_vinculo" and lote is None:
            pendencias.append(criar_pendencia(regra, "ausente", geolot))
        elif regra.verificacao == "geo_geometria" and lote is not None and not lote.valida:
            observado = f"{lote.tipo or 'sem geometria'}: {lote.detalhe}".strip()
            pendencias.append(criar_pendencia(regra, lote.problema or "invalida", observado))
        elif regra.verificacao == "geo_area" and lote is not None and lote.area_m2:
            cadastral = interpretar_numero(campos.get("area_terreno"))
            if cadastral is None or cadastral <= 0:
                continue
            tolerancia = float(str(regra.parametros.get("tolerancia_relativa", 0.1)))
            diferenca = abs(lote.area_m2 - float(cadastral)) / float(cadastral)
            if diferenca > tolerancia:
                observado = (
                    f"cadastro {cadastral} m² · geometria {lote.area_m2:.1f} m² "
                    f"({diferenca:.0%} de diferença)"
                )
                pendencias.append(criar_pendencia(regra, "divergente", observado))
    return pendencias


def extensao(lotes: list[LoteGeo]) -> list[float] | None:
    """Extensao que cobre todos os lotes com geometria.

    Parameters
    ----------
    lotes : list of LoteGeo
        Lotes da importacao.

    Returns
    -------
    list of float or None
        ``[oeste, sul, leste, norte]``, ou ``None`` se nenhum lote tiver extensao.
    """
    caixas = [lote.bbox for lote in lotes if lote.bbox]
    if not caixas:
        return None
    return [
        min(c[0] for c in caixas),
        min(c[1] for c in caixas),
        max(c[2] for c in caixas),
        max(c[3] for c in caixas),
    ]


@cache
def _transformador(crs_metrico: str) -> Transformer:
    """Cria o transformador EPSG:4326 -> sistema metrico (em cache).

    Parameters
    ----------
    crs_metrico : str
        Sistema de destino.

    Returns
    -------
    pyproj.Transformer
        Transformador com ordem ``(x, y)``.
    """
    return Transformer.from_crs("EPSG:4326", crs_metrico, always_xy=True)


def _nome_crs(crs: object) -> str | None:
    """Le o nome do CRS declarado no membro ``crs`` (formato GeoJSON 2008).

    Parameters
    ----------
    crs : object
        Membro ``crs`` do FeatureCollection.

    Returns
    -------
    str or None
        Nome do CRS, ou ``None`` se nao houver.
    """
    if not isinstance(crs, dict):
        return None
    propriedades = crs.get("properties")
    if isinstance(propriedades, dict) and propriedades.get("name"):
        return str(propriedades["name"])
    return None
