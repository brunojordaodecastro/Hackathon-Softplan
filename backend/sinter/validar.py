"""Pré-validador Sinter: regras em código (arquivo JSON versionado) + explicação por LLM.

python validar.py                      # só as regras, sem LLM
python validar.py --llm                # pede a explicação ao servidor de LLM (ver explicacao.py: LLM_API, LLM_BASE_URL, LLM_MODEL)
python validar.py --mostrar-prompt     # mostra exatamente o que a LLM recebe, sem chamar

A LLM NUNCA decide se o registro passa: recebe a pendência já detectada e só explica, e a resposta
é validada em código (explicacao.validar_explicacao) antes de ser usada.

Uso como biblioteca (ex.: pela API): validar_arquivo(conteudo, areas_lotes) devolve um dicionário com
o resumo, os imóveis com suas pendências e os registros prontos; não imprime nem grava nada.
"""
import argparse
import json
import math
import os
import re

try:  # como pacote (backend.sinter.validar) ou como script (python validar.py)
    from . import explicacao
except ImportError:
    import explicacao

SISTEMA = explicacao.SISTEMA

AQUI = os.path.dirname(os.path.abspath(__file__))  # caminhos relativos ao módulo, não ao diretório atual


def caminho(*partes):
    return os.path.join(AQUI, *partes)


REGRAS = json.load(open(caminho("regras_sinter_v1_12.json"), encoding="utf-8"))
DOM = REGRAS["dominios"]
# exemplo de área por lote; na base real a área vem do lotes.geojson (--lotes)
AREAS_MAPA = json.load(open(caminho("areas_lotes_mapa.json"))) if os.path.exists(caminho("areas_lotes_mapa.json")) else {}
LOTES_CARREGADOS = [False]  # vira True com --lotes: só então "lote ausente" é checado


def carregar_lotes(caminho):
    """Área (m²) de cada lote de um GeoJSON em WGS84, pela chave 'geolot' ou 'inscricaoImobiliaria'.
    Projeção local equivalente (erro desprezível para lotes urbanos)."""
    import math
    R = 6371008.8

    def area(anel):
        lat0 = sum(p[1] for p in anel) / len(anel)
        k = math.cos(math.radians(lat0))
        xy = [(math.radians(p[0]) * R * k, math.radians(p[1]) * R) for p in anel]
        return abs(sum(xy[i][0] * xy[i + 1][1] - xy[i + 1][0] * xy[i][1] for i in range(len(xy) - 1))) / 2

    out = {}
    for ft in json.load(open(caminho, encoding="utf-8"))["features"]:
        g, pr = ft["geometry"], ft["properties"]
        polis = [g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"]
        m2 = sum(area(p[0]) - sum(area(h) for h in p[1:]) for p in polis)
        out[str(pr.get("geolot") or pr.get("inscricaoImobiliaria"))] = round(m2, 1)
    return out


def chave_lote(d, areas=None):
    """idParcela, senão a inscrição; unidade '...0035.001' cai no lote '...0035'.
    `areas`: dicionário lote -> m²; sem ele, usa o AREAS_MAPA do módulo."""
    areas = AREAS_MAPA if areas is None else areas
    for k in (d.get("idParcela"), d.get("inscricaoImobiliaria")):
        if k and k in areas:
            return k
    ins = str(d.get("inscricaoImobiliaria") or "")
    base = ins.rsplit(".", 1)[0] if ins.count(".") >= 4 else ins
    return base if base in areas else None


RAG_CAMPOS = {c["campo"]: c for c in json.load(open(caminho("rag", "rag_campos.json"), encoding="utf-8"))}
CAMPOS_PESSOAIS = {"Titular", "ITBI", "TransmitenteITBI", "AdquirenteITBI"}  # nunca vão para a tela nem para a LLM


def desembrulhar(reg):
    """Aceita o registro puro ou o formato de envio por arquivo {"operacao": "I", "ui": {...}}."""
    return reg.get("ui", reg) if isinstance(reg.get("ui"), dict) else reg


def plano(reg):
    reg = desembrulhar(reg)
    d = {}
    for bloco, v in reg.items():
        if bloco in CAMPOS_PESSOAIS or bloco.startswith("_"):
            continue
        if isinstance(v, dict):
            d.update(v)
    return normalizar(d)


CODIGOS = ("tipoImovel", "tpArquitetonico", "destinacaoImovel", "padraoConstrutivo", "bice", "tipoLogradouro")
SIM, NAO = {"true", "s", "sim", "1"}, {"false", "n", "nao", "não", "0", ""}


def normalizar(d):
    """Planilha/CSV costuma trazer código como texto ('2', '0250') e booleano como 'true'/'S'.
    Converte só o que é inequívoco; o resto fica como veio para a regra apontar."""
    for k in CODIGOS:
        v = d.get(k)
        if isinstance(v, str) and v.strip().isascii() and v.strip().isdigit():
            d[k] = int(v.strip())
        elif isinstance(v, float) and v.is_integer():  # pandas: coluna int com vazio vira float (250.0)
            d[k] = int(v)
    tb = d.get("temBairro")
    if isinstance(tb, str) and tb.strip().lower() in SIM | NAO:
        d["temBairro"] = tb.strip().lower() in SIM
    elif not isinstance(tb, bool) and tb in (0, 1):
        d["temBairro"] = bool(tb)
    return d


def vazio(v):
    return v is None or (isinstance(v, float) and v != v) or (isinstance(v, str) and not v.strip())


def numero(v):
    """Número de verdade (int/float), sem booleano e sem NaN; senão None."""
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return None
    return v


def como_veio(v):
    return f" (veio como texto '{v}'; precisa ser número, com ponto decimal)" if isinstance(v, str) else ""


def checar(reg, areas_lotes=None):
    """Falhas de um registro. `areas_lotes` (lote -> m²) liga as regras geográficas: com ele, o
    lote sem polígono (G03) também é checado. Sem ele, usa AREAS_MAPA/LOTES_CARREGADOS do módulo."""
    if areas_lotes is None:
        areas, lotes_carregados = AREAS_MAPA, LOTES_CARREGADOS[0]
    else:
        areas, lotes_carregados = areas_lotes, True
    d = plano(reg)
    tipo = d.get("tipoImovel")
    if isinstance(tipo, bool):  # True == 1 em Python: não pode virar "territorial"
        tipo = None
    falhas = []

    def f(r, msg, valor=None):
        falhas.append({"regra": r["id"], "campo": r["campo"], "problema": msg, "valor": valor,
                       "quem_corrige": r["quem_corrige"], "impede_cib": r["cib"],
                       "explicacao": r.get("explicacao", {})})  # texto fixo: a LLM é opcional

    for r in REGRAS["regras"]:
        c, v, t = r["campo"], d.get(r["campo"]), r["tipo"]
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
                f(r, "o município declarou que tem bairros (temBairro=true), mas o bairro está vazio")
            elif not vazio(v) and len(str(v)) > r["max"]:
                f(r, f"passa de {r['max']} caracteres ({len(str(v))})", v)
        elif t == "ano_plausivel":
            import datetime
            n = numero(v)
            if n is not None and not (r["min"] <= n <= datetime.date.today().year):
                f(r, f"ano {v} fora do plausível ({r['min']} a {datetime.date.today().year})", v)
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
                f(r, "alteração sem DadosGeo: o Sinter apaga os vínculos com o lote; reenvie idLotePonto/idLotePoligono")
        elif t == "regex":
            if vazio(v):
                f(r, "obrigatório e está vazio")
            elif not re.fullmatch(r["padrao"], str(v)):
                dica = "; tire o hífen" if re.fullmatch(r"\d{5}-\d{3}", str(v).strip()) else ""
                f(r, f"formato inválido: precisa ter exatamente 8 dígitos, só números (veio '{v}'){dica}", v)
            elif int(str(v)) < 1000000:
                f(r, f"CEP inexistente (veio '{v}'; os CEPs começam em 01000-000)", v)
        elif t == "geo_lote_ausente":
            if lotes_carregados and chave_lote(d, areas) is None:
                f(r, "imóvel sem polígono correspondente na camada de lotes do mapa; mantido na lista")
        elif t == "geo_area_vs_lote":
            a_mapa = areas.get(chave_lote(d, areas))
            if a_mapa and numero(v) is not None and v > 0 and abs(v - a_mapa) / a_mapa > r["tolerancia"]:
                f(r, f"área no cadastro ({v} m²) difere {abs(v - a_mapa) / a_mapa:.0%} da área do lote no mapa ({a_mapa} m²)", v)
    return falhas


def trechos_extras(campo, k=2):
    """Se rag/rag_chunks.jsonl existir (rode rag/baixar_documentos.py), traz até k trechos
    que citam o campo como PALAVRA INTEIRA, só dos documentos técnicos (sem lei/decreto,
    que são grandes e geram falso positivo). Busca simples, suficiente para a demo."""
    arq = caminho("rag", "rag_chunks.jsonl")
    if not os.path.exists(arq):
        return []
    tecnicos = ("01_", "03_", "04_", "05_", "07_", "08_", "11_")
    rx = re.compile(r"\b" + re.escape(campo) + r"\b", re.I)
    achados, vistos = [], set()
    for linha in open(arq, encoding="utf-8"):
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


CAMPOS_CONTEXTO = ("tipoImovel", "tpArquitetonico", "destinacaoImovel", "areaTerreno", "areaConstruida", "temBairro")


def contexto_imovel(reg):
    """Só estes campos do imóvel vão para a LLM (lista fixa: nada de Titular/ITBI nem endereço)."""
    d = plano(reg)
    return {k: d.get(k) for k in CAMPOS_CONTEXTO if k in d}


def montar_entrada_llm(inscricao, contexto, falha):
    """JSON que a LLM recebe para UMA pendência. `falha` é um item de `pendencias` (o `id` não vai)."""
    falha = {k: v for k, v in falha.items() if k != "id"}
    chave = "areaTerreno_geo" if falha["regra"].startswith("G") else falha["campo"]
    oficial = RAG_CAMPOS.get(chave, {})
    return {"manual": REGRAS["manual"], "inscricao": inscricao, "pendencia": falha,
            "contexto_do_imovel": contexto,
            "trecho_oficial": {"fonte": oficial.get("fonte"), "texto": oficial.get("texto")},
            "trechos_documentos": trechos_extras(falha["campo"])}


def prompt_pendencia(reg, falha):
    return montar_entrada_llm(plano(reg).get("inscricaoImobiliaria"), contexto_imovel(reg), falha)


def explicar(entrada):
    """Resposta crua da LLM, sem validar. Para a tela, use explicar_seguro."""
    return explicacao.chamar_llm(entrada)


def explicar_seguro(entrada, chamar=None):
    """Explicação validada; cai no texto fixo do JSON de regras se a LLM falhar ou for rejeitada."""
    return explicacao.explicar_seguro(entrada, chamar)


def sem_dados_pessoais(reg):
    """Cópia do registro sem os blocos Titular/ITBI (também dentro de "ui") e sem chaves '_'."""
    def limpo(d):
        return {k: v for k, v in d.items() if not k.startswith("_") and k not in CAMPOS_PESSOAIS}
    out = limpo(reg)
    if isinstance(out.get("ui"), dict):
        out["ui"] = limpo(out["ui"])
    return out


def decodificar(bruto):
    """Bytes do upload -> (texto, avisos). UTF-8 (com ou sem BOM); senão latin-1 (Excel antigo)."""
    if isinstance(bruto, str):
        return bruto, []
    try:
        return bruto.decode("utf-8-sig"), []
    except UnicodeDecodeError:
        return bruto.decode("latin-1"), ["arquivo não está em UTF-8; lido como latin-1 (Excel antigo). Confira acentos."]


def validar_arquivo(conteudo, areas_lotes=None):
    """Valida um NDJSON inteiro e devolve dados (não imprime, não grava, não guarda estado).

    conteudo     texto ou bytes do NDJSON (um registro por linha; aceita {"operacao","ui"} ou o registro puro)
    areas_lotes  lote -> m² (de carregar_lotes); com ele, G01 e G03 valem. None: usa o AREAS_MAPA do módulo.

    Devolve:
      manual, total, prontos (podem ir no NDJSON: sem pendência que impeça o CIB), com_alerta,
      percentual, por_regra, avisos,
      imoveis: [{id, linha, inscricao, status, impede_cib, caso, contexto, pendencias[], erro_json}]
        status = "pronto" | "alerta" (só avisos, pode enviar) | "pendente" (impede o CIB) | "invalido"
        pendencia = {id, regra, campo, problema, valor, quem_corrige, impede_cib, explicacao{3 textos}}
      registros_prontos: registros sem Titular/ITBI, na ordem do arquivo, para exportar
    """
    texto, avisos = decodificar(conteudo)
    imoveis, registros_prontos, por_regra, vistas, total = [], [], {}, {}, 0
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
            imoveis.append({"id": iid, "linha": n, "inscricao": None, "status": "invalido", "impede_cib": True,
                            "caso": None, "contexto": {}, "pendencias": [], "erro_json": str(e)})
            continue
        falhas = checar(reg, areas_lotes)
        ins = desembrulhar(reg).get("DadosGeraisImovel", {}).get("inscricaoImobiliaria")
        ins = str(ins).strip().upper() if ins is not None else None
        if ins and ins in vistas:
            rd = next(x for x in REGRAS["regras"] if x["id"] == "D01")
            falhas.append({"regra": "D01", "campo": "inscricaoImobiliaria", "problema": f"inscrição repetida no arquivo (já veio na linha {vistas[ins]})",
                           "valor": ins, "quem_corrige": "servidor", "impede_cib": True, "explicacao": rd["explicacao"]})
        vistas.setdefault(ins, n)
        impede = any(fl["impede_cib"] for fl in falhas)
        if not impede:  # sem falhas, ou só alertas (ex.: área divergente do mapa): pode ir, mas vale revisar
            registros_prontos.append(sem_dados_pessoais(reg))
        for fl in falhas:
            por_regra[fl["regra"]] = por_regra.get(fl["regra"], 0) + 1
        imoveis.append({
            "id": iid, "linha": n, "inscricao": ins, "impede_cib": impede,
            "status": "pendente" if impede else ("alerta" if falhas else "pronto"),
            "caso": reg.get("_caso") or None,  # só nos exemplos simulados
            "contexto": contexto_imovel(reg),
            "pendencias": [{"id": f"{iid}:{fl['regra']}:{fl['campo']}", **fl} for fl in falhas],
            "erro_json": None})
    return {"manual": REGRAS["manual"], "total": total, "prontos": len(registros_prontos),
            "com_alerta": sum(1 for i in imoveis if i["status"] == "alerta"),
            "percentual": round(100 * len(registros_prontos) / total, 1) if total else 0.0,
            "por_regra": por_regra, "avisos": avisos, "imoveis": imoveis,
            "registros_prontos": registros_prontos}


def main(argv=None):
    ap = argparse.ArgumentParser()
    exemplo = next((c for c in (caminho("imoveis_exemplo.ndjson"),
                                caminho("..", "..", "dados_demo", "imoveis_exemplo.ndjson")) if os.path.exists(c)), None)
    ap.add_argument("--arquivo", default=exemplo)
    ap.add_argument("--saida", default="prontos_para_envio.ndjson", help="NDJSON com os registros que podem ser enviados")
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
            print(f"✘ linha {im['linha']}: não é um JSON válido ({im['erro_json']}); registro ignorado")
            continue
        if im["status"] == "pronto":
            print(f"✔ {im['inscricao']}  pronto para envio")
            continue
        impede = im["impede_cib"]
        print(f"{'✘' if impede else '⚠'} {im['inscricao']}  {im['caso'] or ('impede CIB' if impede else 'pode ser enviado; revisar')}")
        for fl in im["pendencias"]:
            print(f"    {fl['regra']} {fl['campo']}: {fl['problema']}  → corrige: {fl['quem_corrige']}"
                  f"{'  [impede CIB]' if fl['impede_cib'] else ''}")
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
    print(f"\nResumo: {r['prontos']}/{r['total']} podem ser enviados ({r['prontos'] / r['total']:.0%}). Pendências por regra: {r['por_regra']}")
    print(f"Regras: {REGRAS['manual']}")


if __name__ == "__main__":
    main()
