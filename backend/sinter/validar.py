"""Pré-validador Sinter: regras em código (arquivo JSON versionado) + explicação por LLM.

python validar.py                   # só as regras, sem LLM
python validar.py --llm             # explica cada pendência (servidor: ver explicacao.py)
python validar.py --mostrar-prompt  # mostra exatamente o que a LLM recebe, sem chamar

A LLM NUNCA decide se o registro passa: recebe a pendência já detectada e só explica, e a resposta
é validada em código (explicacao.validar_explicacao) antes de ser usada.

Uso como biblioteca (ex.: pela API): validar_arquivo(conteudo, areas_lotes) devolve um dicionário
com o resumo, os imóveis com suas pendências e os registros prontos; não imprime nem grava nada.
"""

from __future__ import annotations

import argparse
import datetime
import json
import math
import os
import re
from collections.abc import Callable
from typing import Any

try:  # como pacote (backend.sinter.validar) ou como script (python validar.py)
    from . import explicacao
except ImportError:
    import explicacao

Registro = dict[str, Any]
Falha = dict[str, Any]

SISTEMA = explicacao.SISTEMA

# caminhos relativos ao módulo, não ao diretório atual
AQUI = os.path.dirname(os.path.abspath(__file__))
RAIO_TERRA_M = 6371008.8


def caminho(*partes: str) -> str:
    """Monte o caminho de um arquivo ao lado de validar.py (não depende do diretório atual).

    Parameters
    ----------
    *partes : str
        Pastas e nome do arquivo, a partir da pasta do módulo.

    Returns
    -------
    str
        Caminho completo.
    """
    return os.path.join(AQUI, *partes)


def _ler_json(arquivo: str) -> Any:  # noqa: ANN401  (JSON de formato livre)
    """Leia um arquivo JSON em UTF-8.

    Parameters
    ----------
    arquivo : str
        Caminho do arquivo.

    Returns
    -------
    object
        Conteúdo lido.
    """
    with open(arquivo, encoding="utf-8") as f:
        return json.load(f)


REGRAS = _ler_json(caminho("regras_sinter_v1_12.json"))
DOM = REGRAS["dominios"]
# exemplo de área por lote; na base real a área vem do lotes.geojson (--lotes)
AREAS_MAPA = (
    _ler_json(caminho("areas_lotes_mapa.json"))
    if os.path.exists(caminho("areas_lotes_mapa.json"))
    else {}
)
LOTES_CARREGADOS = [False]  # vira True com --lotes: só então "lote ausente" é checado


def carregar_lotes(caminho: str) -> dict[str, float]:
    """Devolva a área (m²) de cada lote de um GeoJSON em WGS84.

    Usa projeção local equivalente (erro desprezível para lotes urbanos).

    Parameters
    ----------
    caminho : str
        Arquivo GeoJSON com polígonos; a chave do lote é ``geolot`` ou
        ``inscricaoImobiliaria``.

    Returns
    -------
    dict
        Mapa chave do lote -> área em m² (1 casa decimal).
    """

    def area(anel: list[list[float]]) -> float:
        """Devolva a área de um anel de polígono (fórmula do cadarço, em projeção local).

        Parameters
        ----------
        anel : list
            Pontos ``[lon, lat]`` do anel, fechado.

        Returns
        -------
        float
            Área em m².
        """
        lat0 = sum(p[1] for p in anel) / len(anel)
        k = math.cos(math.radians(lat0))
        xy = [
            (math.radians(p[0]) * RAIO_TERRA_M * k, math.radians(p[1]) * RAIO_TERRA_M) for p in anel
        ]
        soma = sum(xy[i][0] * xy[i + 1][1] - xy[i + 1][0] * xy[i][1] for i in range(len(xy) - 1))
        return abs(soma) / 2

    out = {}
    for ft in _ler_json(caminho)["features"]:
        g, pr = ft["geometry"], ft["properties"]
        polis = [g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"]
        m2 = sum(area(p[0]) - sum(area(h) for h in p[1:]) for p in polis)
        out[str(pr.get("geolot") or pr.get("inscricaoImobiliaria"))] = round(m2, 1)
    return out


def chave_lote(d: Registro, areas: dict[str, float] | None = None) -> str | None:
    """Ache a chave do lote de um imóvel: ``idParcela``, senão a inscrição.

    A unidade ``...0035.001`` cai no lote ``...0035``.

    Parameters
    ----------
    d : dict
        Campos do imóvel (saída de ``plano``).
    areas : dict, optional
        Mapa lote -> m². Sem ele, usa ``AREAS_MAPA`` do módulo.

    Returns
    -------
    str or None
        Chave encontrada em ``areas``, ou None se o imóvel não tem lote no mapa.
    """
    areas = AREAS_MAPA if areas is None else areas
    for k in (d.get("idParcela"), d.get("inscricaoImobiliaria")):
        if k and k in areas:
            return k
    ins = str(d.get("inscricaoImobiliaria") or "")
    base = ins.rsplit(".", 1)[0] if ins.count(".") >= 4 else ins
    return base if base in areas else None


RAG_CAMPOS = {c["campo"]: c for c in _ler_json(caminho("rag", "rag_campos.json"))}
# nunca vão para a tela nem para a LLM
CAMPOS_PESSOAIS = {"Titular", "ITBI", "TransmitenteITBI", "AdquirenteITBI"}


def desembrulhar(reg: Registro) -> Registro:
    """Aceite o registro puro ou o formato de envio por arquivo ``{"operacao", "ui"}``.

    Parameters
    ----------
    reg : dict
        Registro lido do NDJSON.

    Returns
    -------
    dict
        O conteúdo de ``ui`` quando existe, senão o próprio registro.
    """
    return reg.get("ui", reg) if isinstance(reg.get("ui"), dict) else reg


def plano(reg: Registro) -> Registro:
    """Junte os blocos do registro em um único dicionário de campos.

    Os blocos Titular/ITBI e as chaves ``_`` ficam de fora.

    Parameters
    ----------
    reg : dict
        Registro lido do NDJSON.

    Returns
    -------
    dict
        Campos do imóvel, já normalizados por ``normalizar``.
    """
    reg = desembrulhar(reg)
    d = {}
    for bloco, v in reg.items():
        if bloco in CAMPOS_PESSOAIS or bloco.startswith("_"):
            continue
        if isinstance(v, dict):
            d.update(v)
    return normalizar(d)


CODIGOS = (
    "tipoImovel",
    "tpArquitetonico",
    "destinacaoImovel",
    "padraoConstrutivo",
    "bice",
    "tipoLogradouro",
)
SIM, NAO = {"true", "s", "sim", "1"}, {"false", "n", "nao", "não", "0", ""}


def normalizar(d: Registro) -> Registro:
    """Converta o que é inequívoco: código em texto vira inteiro e ``temBairro`` vira booleano.

    Planilha e CSV costumam trazer código como texto (``'2'``, ``'0250'``) e booleano como
    ``'true'``/``'S'``.

    Parameters
    ----------
    d : dict
        Bloco do registro (alterado no lugar).

    Returns
    -------
    dict
        O mesmo dicionário. O que não for inequívoco fica como veio, para a regra apontar.
    """
    for k in CODIGOS:
        v = d.get(k)
        if isinstance(v, str) and v.strip().isascii() and v.strip().isdigit():
            d[k] = int(v.strip())
        elif isinstance(v, float) and v.is_integer():
            d[k] = int(v)  # pandas: coluna int com vazio vira float (250.0)
    tb = d.get("temBairro")
    if isinstance(tb, str) and tb.strip().lower() in SIM | NAO:
        d["temBairro"] = tb.strip().lower() in SIM
    elif not isinstance(tb, bool) and tb in (0, 1):
        d["temBairro"] = bool(tb)
    return d


def vazio(v: object) -> bool:
    """Diga se o valor conta como vazio (None, NaN ou texto em branco).

    Parameters
    ----------
    v : object
        Valor do campo.

    Returns
    -------
    bool
        True se estiver vazio.
    """
    return v is None or (isinstance(v, float) and v != v) or (isinstance(v, str) and not v.strip())


def numero(v: object) -> int | float | None:
    """Aceite só número de verdade (int ou float), sem booleano e sem NaN.

    Parameters
    ----------
    v : object
        Valor do campo.

    Returns
    -------
    int or float or None
        O próprio valor, ou None se não for número.
    """
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return None
    return v


def como_veio(v: object) -> str:
    """Explique, quando o valor veio como texto, que ele precisa ser número.

    Parameters
    ----------
    v : object
        Valor do campo.

    Returns
    -------
    str
        Frase para acrescentar ao problema, ou texto vazio.
    """
    if isinstance(v, str):
        return f" (veio como texto '{v}'; precisa ser número, com ponto decimal)"
    return ""


def checar(reg: Registro, areas_lotes: dict[str, float] | None = None) -> list[Falha]:
    """Aplique as regras do JSON a um registro e liste as falhas.

    Parameters
    ----------
    reg : dict
        Registro lido do NDJSON.
    areas_lotes : dict, optional
        Mapa lote -> m². Com ele, as regras geográficas valem (G01 e G03). Sem ele, usa
        ``AREAS_MAPA`` e ``LOTES_CARREGADOS`` do módulo.

    Returns
    -------
    list of dict
        Falhas com ``regra``, ``campo``, ``problema``, ``valor``, ``quem_corrige``,
        ``impede_cib`` e ``explicacao`` (texto fixo do JSON de regras).
    """
    if areas_lotes is None:
        areas, lotes_carregados = AREAS_MAPA, LOTES_CARREGADOS[0]
    else:
        areas, lotes_carregados = areas_lotes, True
    d = plano(reg)
    tipo = d.get("tipoImovel")
    if isinstance(tipo, bool):  # True == 1 em Python: não pode virar "territorial"
        tipo = None
    falhas: list[Falha] = []

    def f(r: dict[str, Any], msg: str, valor: object = None) -> None:
        """Registre uma falha da regra ``r`` na lista de falhas do registro.

        Parameters
        ----------
        r : dict
            Regra do JSON de regras.
        msg : str
            Descrição do problema.
        valor : object, optional
            Valor do campo que causou a falha.

        Returns
        -------
        None
            Acrescenta a falha em ``falhas`` (variável da função externa).
        """
        falhas.append(
            {
                "regra": r["id"],
                "campo": r["campo"],
                "problema": msg,
                "valor": valor,
                "quem_corrige": r["quem_corrige"],
                "impede_cib": r["cib"],
                "explicacao": r.get("explicacao", {}),  # texto fixo: a LLM é opcional
            }
        )

    for r in REGRAS["regras"]:
        v, t = d.get(r["campo"]), r["tipo"]
        if t == "obrigatorio_texto":
            if vazio(v):
                f(r, "obrigatório e está vazio")
            elif len(str(v)) > r["max"]:
                f(r, f"passa de {r['max']} caracteres", v)
        elif t == "dominio":
            if vazio(v):
                if r.get("obrigatorio"):
                    f(r, "obrigatório e está vazio")
            elif str(v) not in DOM[r["dominio"]]:
                f(r, f"código {v} não existe na tabela de {r['dominio']}", v)
        elif t == "faixa_inteiro":
            if vazio(v):
                if r.get("obrigatorio"):
                    f(r, "obrigatório e está vazio")
            elif isinstance(v, bool) or not isinstance(v, int) or not (r["min"] <= v <= r["max"]):
                f(r, f"código {v} fora da tabela oficial ({r['min']} a {r['max']})", v)
        elif t == "condicional_tipo":
            if tipo == 1 and not vazio(v):
                f(r, "imóvel territorial (sem edificação) não pode ter este campo", v)
            elif tipo == 2 and vazio(v) and r.get("tipo2") == "obrigatorio":
                f(r, "imóvel predial (com edificação) exige este campo")
            elif r.get("numerico") and not vazio(v) and (numero(v) is None or v <= 0):
                f(r, "precisa ser um número maior que zero (m²)" + como_veio(v), v)
            elif "dominio" in r and not vazio(v) and str(v) not in DOM[r["dominio"]]:
                f(r, f"código {v} não existe na tabela de {r['dominio']}", v)
        elif t == "numero_positivo":
            if vazio(v) or numero(v) is None or v <= 0:
                f(r, "precisa ser um número maior que zero (m²)" + como_veio(v), v)
        elif t == "obrigatorio_se_tipo3":
            if tipo == 3 and vazio(v):
                f(r, "bem de características especiais (tipo 3) exige o código BICE")
            elif not vazio(v) and str(v) not in DOM[r["dominio"]]:
                f(r, f"código {v} não existe na tabela BICE", v)
        elif t == "obrigatorio_se_temBairro":
            if d.get("temBairro") is True and vazio(v):
                f(
                    r,
                    "o município declarou que tem bairros (temBairro=true),"
                    " mas o bairro está vazio",
                )
            elif not vazio(v) and len(str(v)) > r["max"]:
                f(r, f"passa de {r['max']} caracteres ({len(str(v))})", v)
        elif t == "ano_plausivel":
            n = numero(v)
            ano = datetime.date.today().year
            if n is not None and not (r["min"] <= n <= ano):
                f(r, f"ano {v} fora do plausível ({r['min']} a {ano})", v)
        elif t == "razao_construida_terreno":
            ac, at = numero(v), numero(d.get("areaTerreno"))
            if ac and at and ac > 0 and at > 0 and ac / at > r["max_razao"]:
                f(r, f"área construída ({ac} m²) é {ac / at:.0f}x a do terreno ({at} m²)", v)
        elif t == "booleano":
            if v is not None and not isinstance(v, bool):
                f(r, f"precisa ser true ou false (veio '{v}')", v)
        elif t == "alteracao_preserva_vinculo":
            ui = desembrulhar(reg)
            if str(reg.get("operacao", "")).upper() == "A" and not ui.get("DadosGeo"):
                f(
                    r,
                    "alteração sem DadosGeo: o Sinter apaga os vínculos com o lote;"
                    " reenvie idLotePonto/idLotePoligono",
                )
        elif t == "regex":
            if vazio(v):
                f(r, "obrigatório e está vazio")
            elif not re.fullmatch(r["padrao"], str(v)):
                dica = "; tire o hífen" if re.fullmatch(r"\d{5}-\d{3}", str(v).strip()) else ""
                f(
                    r,
                    "formato inválido: precisa ter exatamente 8 dígitos, só números"
                    f" (veio '{v}'){dica}",
                    v,
                )
            elif int(str(v)) < 1000000:
                f(r, f"CEP inexistente (veio '{v}'; os CEPs começam em 01000-000)", v)
        elif t == "geo_lote_ausente":
            if lotes_carregados and chave_lote(d, areas) is None:
                f(
                    r,
                    "imóvel sem polígono correspondente na camada de lotes do mapa;"
                    " mantido na lista",
                )
        elif t == "geo_area_vs_lote":
            a_mapa = areas.get(chave_lote(d, areas))
            if (
                a_mapa
                and numero(v) is not None
                and v > 0
                and abs(v - a_mapa) / a_mapa > r["tolerancia"]
            ):
                dif = abs(v - a_mapa) / a_mapa
                f(
                    r,
                    f"área no cadastro ({v} m²) difere {dif:.0%} da área do lote no mapa"
                    f" ({a_mapa} m²)",
                    v,
                )
    return falhas


def trechos_extras(campo: str, k: int = 2) -> list[dict[str, Any]]:
    """Busque trechos dos documentos oficiais que citam o campo como palavra inteira.

    Só olha os documentos técnicos (sem lei e decreto, que são grandes e geram falso
    positivo). Busca simples, suficiente para a demo.

    Parameters
    ----------
    campo : str
        Nome do campo do Sinter.
    k : int, optional
        Máximo de trechos.

    Returns
    -------
    list of dict
        Itens com ``fonte``, ``pagina`` e ``texto`` (até 800 caracteres). Lista vazia se o
        ``rag_chunks.jsonl`` não existir.
    """
    arq = caminho("rag", "rag_chunks.jsonl")
    if not os.path.exists(arq):
        return []
    tecnicos = ("01_", "03_", "04_", "05_", "07_", "08_", "11_")
    rx = re.compile(r"\b" + re.escape(campo) + r"\b", re.I)
    achados, vistos = [], set()
    with open(arq, encoding="utf-8") as linhas:
        for linha in linhas:
            t = json.loads(linha)
            if not t["fonte"].startswith(tecnicos) or not rx.search(t["texto"]):
                continue
            chave = t["texto"][:200]
            if chave in vistos:
                continue
            vistos.add(chave)
            achados.append({"fonte": t["fonte"], "pagina": t["pagina"], "texto": t["texto"][:800]})
            if len(achados) >= k:
                break
    return achados


CAMPOS_CONTEXTO = (
    "tipoImovel",
    "tpArquitetonico",
    "destinacaoImovel",
    "areaTerreno",
    "areaConstruida",
    "temBairro",
)


def contexto_imovel(reg: Registro) -> dict[str, Any]:
    """Escolha os campos do imóvel que podem ir para a LLM.

    A lista é fixa (``CAMPOS_CONTEXTO``): nada de Titular, ITBI ou endereço.

    Parameters
    ----------
    reg : dict
        Registro lido do NDJSON.

    Returns
    -------
    dict
        Subconjunto de ``CAMPOS_CONTEXTO`` presente no registro.
    """
    d = plano(reg)
    return {k: d.get(k) for k in CAMPOS_CONTEXTO if k in d}


def montar_entrada_llm(
    inscricao: str | None, contexto: dict[str, Any], falha: Falha
) -> dict[str, Any]:
    """Monte o JSON que a LLM recebe para UMA pendência.

    Parameters
    ----------
    inscricao : str or None
        Inscrição imobiliária do imóvel.
    contexto : dict
        Saída de ``contexto_imovel``.
    falha : dict
        Item de ``pendencias`` (o ``id`` não vai para a LLM).

    Returns
    -------
    dict
        Manual, inscrição, pendência, contexto, trecho oficial e trechos dos documentos.
    """
    falha = {k: v for k, v in falha.items() if k != "id"}
    chave = "areaTerreno_geo" if falha["regra"].startswith("G") else falha["campo"]
    oficial = RAG_CAMPOS.get(chave, {})
    return {
        "manual": REGRAS["manual"],
        "inscricao": inscricao,
        "pendencia": falha,
        "contexto_do_imovel": contexto,
        "trecho_oficial": {"fonte": oficial.get("fonte"), "texto": oficial.get("texto")},
        "trechos_documentos": trechos_extras(falha["campo"]),
    }


def prompt_pendencia(reg: Registro, falha: Falha) -> dict[str, Any]:
    """Monte a entrada da LLM a partir do registro (atalho de ``montar_entrada_llm``).

    Parameters
    ----------
    reg : dict
        Registro lido do NDJSON.
    falha : dict
        Falha devolvida por ``checar``.

    Returns
    -------
    dict
        Mesmo formato de ``montar_entrada_llm``.
    """
    inscricao = plano(reg).get("inscricaoImobiliaria")
    return montar_entrada_llm(inscricao, contexto_imovel(reg), falha)


def explicar(entrada: dict[str, Any]) -> object:
    """Peça a explicação à LLM e devolva a resposta crua, sem validar.

    Parameters
    ----------
    entrada : dict
        Saída de ``montar_entrada_llm``.

    Returns
    -------
    object
        JSON da resposta. Para a tela, use ``explicar_seguro``.
    """
    return explicacao.chamar_llm(entrada)


def explicar_seguro(
    entrada: dict[str, Any], chamar: Callable[[dict[str, Any]], object] | None = None
) -> dict[str, Any]:
    """Peça a explicação à LLM, valide a resposta e use o texto fixo se ela falhar.

    Parameters
    ----------
    entrada : dict
        Saída de ``montar_entrada_llm``.
    chamar : callable, optional
        Função que substitui a chamada à LLM (testes).

    Returns
    -------
    dict
        ``para_servidor``, ``para_cidadao``, ``documento_sugerido``, ``origem`` (``llm`` ou
        ``regra``) e ``motivos_rejeicao``.
    """
    return explicacao.explicar_seguro(entrada, chamar)


def sem_dados_pessoais(reg: Registro) -> Registro:
    """Remova do registro os blocos Titular/ITBI (também dentro de ``ui``) e as chaves ``_``.

    Parameters
    ----------
    reg : dict
        Registro lido do NDJSON.

    Returns
    -------
    dict
        Cópia pronta para exportar.
    """

    def limpo(d: Registro) -> Registro:
        """Remova de um dicionário as chaves ``_`` e os campos pessoais.

        Parameters
        ----------
        d : dict
            Dicionário do registro.

        Returns
        -------
        dict
            Cópia filtrada.
        """
        return {k: v for k, v in d.items() if not k.startswith("_") and k not in CAMPOS_PESSOAIS}

    out = limpo(reg)
    if isinstance(out.get("ui"), dict):
        out["ui"] = limpo(out["ui"])
    return out


def decodificar(bruto: bytes | str) -> tuple[str, list[str]]:
    """Converta os bytes do upload em texto.

    Tenta UTF-8 (com ou sem BOM) e, se falhar, latin-1 (Excel antigo).

    Parameters
    ----------
    bruto : bytes or str
        Conteúdo do arquivo.

    Returns
    -------
    tuple
        ``(texto, avisos)``; ``avisos`` é a lista de mensagens (por exemplo, latin-1 usado).
    """
    if isinstance(bruto, str):
        return bruto, []
    try:
        return bruto.decode("utf-8-sig"), []
    except UnicodeDecodeError:
        aviso = "arquivo não está em UTF-8; lido como latin-1 (Excel antigo). Confira acentos."
        return bruto.decode("latin-1"), [aviso]


def validar_arquivo(
    conteudo: bytes | str, areas_lotes: dict[str, float] | None = None
) -> dict[str, Any]:
    """Confira um NDJSON inteiro e devolva os dados (não imprime, não grava, não guarda estado).

    Cada item de ``imoveis`` tem ``id``, ``linha``, ``inscricao``, ``status`` (``pronto``,
    ``alerta``, ``pendente`` ou ``invalido``), ``impede_cib``, ``caso``, ``contexto``,
    ``pendencias`` e ``erro_json``. Cada pendência tem ``id``, ``regra``, ``campo``,
    ``problema``, ``valor``, ``quem_corrige``, ``impede_cib`` e ``explicacao``.
    ``registros_prontos`` sai sem Titular/ITBI.

    Parameters
    ----------
    conteudo : str or bytes
        NDJSON, um registro por linha; aceita ``{"operacao", "ui"}`` ou o registro puro.
    areas_lotes : dict, optional
        Mapa lote -> m² (de ``carregar_lotes``). Com ele, G01 e G03 valem. Sem ele, usa
        ``AREAS_MAPA`` do módulo.

    Returns
    -------
    dict
        ``manual``, ``total``, ``prontos`` (podem ir no NDJSON), ``com_alerta``,
        ``percentual``, ``por_regra``, ``avisos``, ``imoveis`` e ``registros_prontos``.
    """
    texto, avisos = decodificar(conteudo)
    imoveis: list[dict[str, Any]] = []
    registros_prontos: list[Registro] = []
    por_regra: dict[str, int] = {}
    vistas: dict[str | None, int] = {}
    total = 0
    for n, linha in enumerate(texto.splitlines(), 1):
        if not linha.strip():
            continue
        total += 1
        iid = f"L{n}"
        try:
            reg = json.loads(linha)
            for bloco in desembrulhar(reg).values():
                if isinstance(bloco, dict):
                    normalizar(bloco)
        except (json.JSONDecodeError, AttributeError) as e:
            por_regra["JSON"] = por_regra.get("JSON", 0) + 1
            imoveis.append(
                {
                    "id": iid,
                    "linha": n,
                    "inscricao": None,
                    "status": "invalido",
                    "impede_cib": True,
                    "caso": None,
                    "contexto": {},
                    "pendencias": [],
                    "erro_json": str(e),
                }
            )
            continue
        falhas = checar(reg, areas_lotes)
        ins = desembrulhar(reg).get("DadosGeraisImovel", {}).get("inscricaoImobiliaria")
        ins = str(ins).strip().upper() if ins is not None else None
        if ins and ins in vistas:
            rd = next(x for x in REGRAS["regras"] if x["id"] == "D01")
            falhas.append(
                {
                    "regra": "D01",
                    "campo": "inscricaoImobiliaria",
                    "problema": f"inscrição repetida no arquivo (já veio na linha {vistas[ins]})",
                    "valor": ins,
                    "quem_corrige": "servidor",
                    "impede_cib": True,
                    "explicacao": rd["explicacao"],
                }
            )
        vistas.setdefault(ins, n)
        impede = any(fl["impede_cib"] for fl in falhas)
        if not impede:
            # sem falhas, ou só alertas (ex.: área divergente do mapa): pode ir, mas vale revisar
            registros_prontos.append(sem_dados_pessoais(reg))
        for fl in falhas:
            por_regra[fl["regra"]] = por_regra.get(fl["regra"], 0) + 1
        imoveis.append(
            {
                "id": iid,
                "linha": n,
                "inscricao": ins,
                "impede_cib": impede,
                "status": "pendente" if impede else ("alerta" if falhas else "pronto"),
                "caso": reg.get("_caso") or None,  # só nos exemplos simulados
                "contexto": contexto_imovel(reg),
                "pendencias": [{"id": f"{iid}:{fl['regra']}:{fl['campo']}", **fl} for fl in falhas],
                "erro_json": None,
            }
        )
    return {
        "manual": REGRAS["manual"],
        "total": total,
        "prontos": len(registros_prontos),
        "com_alerta": sum(1 for i in imoveis if i["status"] == "alerta"),
        "percentual": round(100 * len(registros_prontos) / total, 1) if total else 0.0,
        "por_regra": por_regra,
        "avisos": avisos,
        "imoveis": imoveis,
        "registros_prontos": registros_prontos,
    }


def main(argv: list[str] | None = None) -> None:
    """Rode o validador pela linha de comando: valida, imprime e grava o NDJSON dos prontos.

    Parameters
    ----------
    argv : list of str, optional
        Argumentos da linha de comando (padrão: ``sys.argv``).

    Returns
    -------
    None
        Imprime o resultado e grava ``--saida``; encerra com código 0 se o arquivo não tiver
        registros.
    """
    ap = argparse.ArgumentParser()
    opcoes = (
        caminho("imoveis_exemplo.ndjson"),
        caminho("..", "..", "dados_demo", "imoveis_exemplo.ndjson"),
    )
    exemplo = next((c for c in opcoes if os.path.exists(c)), None)
    ap.add_argument("--arquivo", default=exemplo)
    ap.add_argument(
        "--saida",
        default="prontos_para_envio.ndjson",
        help="NDJSON com os registros que podem ser enviados",
    )
    ap.add_argument("--llm", action="store_true")
    ap.add_argument("--mostrar-prompt", action="store_true")
    ap.add_argument("--lotes", help="GeoJSON dos lotes (WGS84) para a regra de área G01")
    a = ap.parse_args(argv)
    areas = carregar_lotes(a.lotes) if a.lotes else None

    with open(a.arquivo, "rb") as f:
        r = validar_arquivo(f.read(), areas)
    for aviso in r["avisos"]:
        print(f"⚠ {aviso}")
    for im in r["imoveis"]:
        if im["status"] == "invalido":
            print(
                f"✘ linha {im['linha']}: não é um JSON válido ({im['erro_json']});"
                " registro ignorado"
            )
            continue
        if im["status"] == "pronto":
            print(f"✔ {im['inscricao']}  pronto para envio")
            continue
        impede = im["impede_cib"]
        rotulo = im["caso"] or ("impede CIB" if impede else "pode ser enviado; revisar")
        print(f"{'✘' if impede else '⚠'} {im['inscricao']}  {rotulo}")
        for fl in im["pendencias"]:
            print(
                f"    {fl['regra']} {fl['campo']}: {fl['problema']}"
                f"  → corrige: {fl['quem_corrige']}"
                f"{'  [impede CIB]' if fl['impede_cib'] else ''}"
            )
            if a.mostrar_prompt or a.llm:
                entrada = montar_entrada_llm(im["inscricao"], im["contexto"], fl)
                if a.mostrar_prompt:
                    print("    ENTRADA DA LLM:", json.dumps(entrada, ensure_ascii=False))
                if a.llm:
                    print("    LLM:", json.dumps(explicar_seguro(entrada), ensure_ascii=False))

    with open(a.saida, "w", encoding="utf-8") as f:
        for p in r["registros_prontos"]:
            f.write(json.dumps(p, ensure_ascii=False) + "\n")
    if not r["total"]:
        print("Arquivo sem registros.")
        raise SystemExit(0)
    pct = r["prontos"] / r["total"]
    print(
        f"\nResumo: {r['prontos']}/{r['total']} podem ser enviados ({pct:.0%})."
        f" Pendências por regra: {r['por_regra']}"
    )
    print(f"Regras: {REGRAS['manual']}")


if __name__ == "__main__":
    main()
