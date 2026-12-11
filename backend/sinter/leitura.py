"""Leitura dos arquivos da importacao: ``imoveis.csv`` e ``lotes.geojson``."""

from __future__ import annotations

import csv
import io
import json
from dataclasses import dataclass

from shapely.errors import GEOSException
from shapely.geometry import mapping, shape
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union
from shapely.validation import explain_validity

CABECALHO_IMOVEIS = (
    "geolot",
    "codigo_cadastro",
    "inscricaoImobiliaria",
    "tipoImovel",
    "areaTerreno",
    "temBairro",
    "tipoLogradouro",
    "nomeLogradouro",
    "bairro",
    "cep",
    "tpArquitetonico",
    "destinacaoImovel",
    "areaConstruida",
)
"""Cabecalho exato esperado em ``imoveis.csv``."""

TIPOS_GEOMETRIA = frozenset({"Polygon", "MultiPolygon"})
"""Tipos de geometria aceitos para os lotes."""


class ErroImportacao(ValueError):
    """Arquivo de entrada ilegivel ou fora do formato esperado."""


@dataclass(frozen=True)
class LinhaImovel:
    """Registro de ``imoveis.csv`` com os valores originais em texto.

    Attributes
    ----------
    numero : int
        Linha do arquivo onde o registro termina (o cabecalho e a linha 1).
    valores : dict of str to (str or None)
        Valor de cada coluna, sem espacos nas pontas. Celula vazia vira
        ``None``. Nenhum valor e convertido: inscricao, geolot e CEP
        continuam como texto.
    """

    numero: int
    valores: dict[str, str | None]


@dataclass(frozen=True)
class Lote:
    """Lote de ``lotes.geojson``, agrupado por ``geolot``.

    Attributes
    ----------
    geolot : str
        Chave municipal do lote.
    geometria : dict or None
        Geometria GeoJSON valida, em longitude/latitude. ``None`` se invalida.
    ponto : tuple of float or None
        ``(longitude, latitude)`` de um ponto garantidamente dentro do lote.
        ``None`` se a geometria for invalida.
    erro : str or None
        Motivo da invalidade; ``None`` se a geometria for valida.
    """

    geolot: str
    geometria: dict | None
    ponto: tuple[float, float] | None
    erro: str | None

    @property
    def valido(self) -> bool:
        """Indica se o lote tem geometria utilizavel no mapa."""
        return self.erro is None


def ler_imoveis(conteudo: bytes) -> list[LinhaImovel]:
    """Le ``imoveis.csv`` (UTF-8, com ou sem BOM, separado por virgula).

    Parameters
    ----------
    conteudo : bytes
        Conteudo bruto do arquivo.

    Returns
    -------
    list of LinhaImovel
        Registros na ordem do arquivo. Linhas em branco sao ignoradas.

    Raises
    ------
    ErroImportacao
        Se o arquivo nao for UTF-8, o cabecalho for diferente do esperado,
        alguma linha tiver outra quantidade de colunas ou nao houver registros.
    """
    try:
        texto = conteudo.decode("utf-8-sig")
    except UnicodeDecodeError as erro:
        raise ErroImportacao("imoveis.csv precisa estar em UTF-8.") from erro
    leitor = csv.reader(io.StringIO(texto, newline=""))
    cabecalho = [coluna.strip() for coluna in next(leitor, [])]
    if not cabecalho:
        raise ErroImportacao("imoveis.csv está vazio.")
    if "resultado_esperado" in cabecalho:
        raise ErroImportacao(
            "Este arquivo é o gabarito do teste. Ele serve só para conferir o resultado "
            "e não entra na importação. Selecione imoveis.csv."
        )
    if tuple(cabecalho) != CABECALHO_IMOVEIS:
        faltando = [c for c in CABECALHO_IMOVEIS if c not in cabecalho]
        extras = [c for c in cabecalho if c not in CABECALHO_IMOVEIS]
        detalhes = []
        if faltando:
            detalhes.append(f"faltam {', '.join(faltando)}")
        if extras:
            detalhes.append(f"sobram {', '.join(extras)}")
        if not detalhes:
            detalhes.append("as colunas estão fora da ordem esperada")
        raise ErroImportacao(
            f"Cabeçalho de imoveis.csv diferente do esperado: {'; '.join(detalhes)}."
        )
    linhas = []
    for celulas in leitor:
        if not any(celula.strip() for celula in celulas):
            continue
        if len(celulas) != len(CABECALHO_IMOVEIS):
            raise ErroImportacao(
                f"A linha {leitor.line_num} de imoveis.csv tem {len(celulas)} colunas; "
                f"o esperado são {len(CABECALHO_IMOVEIS)}."
            )
        valores = {
            campo: (celula.strip() or None)
            for campo, celula in zip(CABECALHO_IMOVEIS, celulas, strict=True)
        }
        linhas.append(LinhaImovel(numero=leitor.line_num, valores=valores))
    if not linhas:
        raise ErroImportacao("imoveis.csv não tem registros.")
    return linhas


def ler_lotes(conteudo: bytes) -> dict[str, Lote]:
    """Le ``lotes.geojson`` e valida a geometria de cada lote.

    Feicoes com o mesmo ``geolot`` sao unidas em uma geometria so. Feicoes
    sem ``geolot`` sao ignoradas, porque nao ha como liga-las ao cadastro.

    Parameters
    ----------
    conteudo : bytes
        Conteudo bruto do arquivo (FeatureCollection em WGS84).

    Returns
    -------
    dict of str to Lote
        Lotes por ``geolot``, na ordem do arquivo.

    Raises
    ------
    ErroImportacao
        Se o arquivo nao for JSON em UTF-8 ou nao for uma FeatureCollection.
    """
    try:
        dados = json.loads(conteudo.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as erro:
        raise ErroImportacao("lotes.geojson não é um JSON válido em UTF-8.") from erro
    feicoes = dados.get("features") if isinstance(dados, dict) else None
    if not isinstance(feicoes, list) or dados.get("type") != "FeatureCollection":
        raise ErroImportacao("lotes.geojson precisa ser uma FeatureCollection.")
    partes: dict[str, list[tuple[dict, BaseGeometry | None, str | None]]] = {}
    for feicao in feicoes:
        if not isinstance(feicao, dict):
            continue
        propriedades = feicao.get("properties") or {}
        geolot = str(propriedades.get("geolot") or "").strip()
        if not geolot:
            continue
        bruta = feicao.get("geometry")
        geometria, erro = _validar_geometria(bruta)
        partes.setdefault(geolot, []).append((bruta, geometria, erro))
    return {geolot: _montar_lote(geolot, itens) for geolot, itens in partes.items()}


def _validar_geometria(bruta: object) -> tuple[BaseGeometry | None, str | None]:
    """Converta e valide a geometria GeoJSON de uma feicao.

    Parameters
    ----------
    bruta : object
        Valor do campo ``geometry`` da feicao.

    Returns
    -------
    tuple
        ``(geometria, None)`` se valida, ou ``(None, motivo)`` se invalida.
    """
    if not isinstance(bruta, dict):
        return None, "feição sem geometria"
    tipo = bruta.get("type")
    if tipo not in TIPOS_GEOMETRIA:
        return None, f"tipo {tipo!r} não aceito; use Polygon ou MultiPolygon"
    try:
        geometria = shape(bruta)
    except (GEOSException, ValueError, TypeError, KeyError, IndexError, AttributeError) as erro:
        return None, f"coordenadas malformadas ({erro})"
    if geometria.is_empty:
        return None, "geometria vazia"
    if not geometria.is_valid:
        return None, f"geometria inválida ({explain_validity(geometria)})"
    minx, miny, maxx, maxy = geometria.bounds
    if not (-180 <= minx <= maxx <= 180 and -90 <= miny <= maxy <= 90):
        return None, "coordenadas fora da faixa de longitude/latitude (WGS84)"
    return geometria, None


def _montar_lote(geolot: str, itens: list[tuple[dict, BaseGeometry | None, str | None]]) -> Lote:
    """Junta as feicoes de um ``geolot`` em um :class:`Lote`.

    Parameters
    ----------
    geolot : str
        Chave do lote.
    itens : list of tuple
        ``(geometria_bruta, geometria, erro)`` de cada feicao do lote.

    Returns
    -------
    Lote
        Lote valido com a geometria original (ou a uniao, se houver mais de
        uma feicao), ou lote invalido com o primeiro motivo encontrado.
    """
    erros = [erro for _, _, erro in itens if erro]
    if erros:
        return Lote(geolot=geolot, geometria=None, ponto=None, erro=erros[0])
    if len(itens) == 1:
        bruta, geometria, _ = itens[0]
    else:
        geometria = unary_union([g for _, g, _ in itens])
        bruta = mapping(geometria)
    ponto = geometria.representative_point()
    return Lote(geolot=geolot, geometria=bruta, ponto=(ponto.x, ponto.y), erro=None)
