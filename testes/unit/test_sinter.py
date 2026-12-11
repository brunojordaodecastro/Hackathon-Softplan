"""Testes do pré-validador Sinter: validar_arquivo (dados) e validação da resposta da LLM.

Rodam sem rede, sem Neo4j e sem servidor de modelo. Os 40 imóveis de São Bento e a base com
falhas inseridas ficam em dados_demo/.
"""

import csv
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from backend.sinter import explicacao, validar

RAIZ = Path(__file__).resolve().parents[2]
DEMO = RAIZ / "dados_demo"


@pytest.mark.parametrize(
    "script",
    [["testes_ficticios.py"], ["testes_falhas.py", "500"]],
    ids=["40_casos_de_borda", "fuzz_500_e_arquivos_ruins"],
)
def test_baterias_do_validador_passam(script):
    """Roda as baterias de testes/sinter/ como script (cada uma sai com 1 se algo falhar)."""
    r = subprocess.run(
        [sys.executable, str(RAIZ / "testes" / "sinter" / script[0]), *script[1:]],
        cwd=RAIZ,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        timeout=300,
    )
    assert r.returncode == 0, r.stdout[-3000:] + r.stderr[-2000:]


def _ler(caminho):
    return Path(caminho).read_bytes()


def _reg(**dados):
    """Registro mínimo válido (predial) com os campos sobrescritos em `dados`."""
    geral = {
        "inscricaoImobiliaria": "FIC-0001",
        "tipoImovel": 2,
        "tpArquitetonico": 1,
        "destinacaoImovel": 1,
        "areaTerreno": 360.0,
        "areaConstruida": 120.0,
        "temBairro": True,
    }
    end = {
        "tipoLogradouro": 250,
        "nomeLogradouro": "DAS ARAUCARIAS",
        "bairro": "CENTRO",
        "cep": "89287375",
    }
    geral.update({k: v for k, v in dados.items() if k in geral or k not in end})
    end.update({k: v for k, v in dados.items() if k in end})
    return {"operacao": "I", "ui": {"DadosGeraisImovel": geral, "EnderecoImovel": end}}


def _ndjson(*regs):
    return "\n".join(json.dumps(r, ensure_ascii=False) for r in regs).encode("utf-8")


# ---------- validar_arquivo ----------


def test_base_real_sao_bento_40_de_40_com_3_alertas_de_area():
    areas = validar.carregar_lotes(DEMO / "sao_bento" / "lotes.geojson")
    r = validar.validar_arquivo(_ler(DEMO / "sao_bento" / "inclusoes.ndjson"), areas)
    assert (r["total"], r["prontos"], r["percentual"]) == (40, 40, 100.0)
    assert r["por_regra"] == {"G01": 3}
    alertas = sorted(i["inscricao"] for i in r["imoveis"] if i["status"] == "alerta")
    assert alertas == ["01.06.0003.1285", "01.17.0021.0470", "01.17.0070.0225"]
    assert all(not i["impede_cib"] for i in r["imoveis"])
    assert len(r["registros_prontos"]) == 40


def test_base_com_falhas_acerta_o_gabarito():
    base = DEMO / "sao_bento_falhas"
    areas = validar.carregar_lotes(base / "lotes.geojson")
    r = validar.validar_arquivo(_ler(base / "inclusoes.ndjson"), areas)
    por_ins = {i["inscricao"]: {p["campo"] for p in i["pendencias"]} for i in r["imoveis"]}
    gabarito = list(csv.DictReader((base / "gabarito.csv").open(encoding="utf-8-sig")))
    assert len(gabarito) == 6
    for g in gabarito:
        # "polígono ausente" aponta o lote do mapa, não uma linha do NDJSON com problema próprio
        assert g["campo"] in por_ins.get(g["inscricaoImobiliaria"], set()), g["resultado_esperado"]


def test_exemplos_simulados_so_um_pronto():
    r = validar.validar_arquivo(_ler(DEMO / "imoveis_exemplo.ndjson"))
    assert (r["total"], r["prontos"]) == (10, 1)
    assert {i["status"] for i in r["imoveis"]} <= {"pronto", "alerta", "pendente"}


def test_nao_guarda_estado_entre_chamadas():
    antes = dict(validar.AREAS_MAPA)
    fora = _reg(areaTerreno=360.0)
    com_lote = validar.validar_arquivo(_ndjson(fora), {"FIC-0001": 360.0})
    sem_lote = validar.validar_arquivo(_ndjson(fora), {"OUTRO": 100.0})
    assert com_lote["imoveis"][0]["status"] == "pronto"
    assert [p["regra"] for p in sem_lote["imoveis"][0]["pendencias"]] == [
        "G03"
    ]  # lote ausente no mapa
    assert antes == validar.AREAS_MAPA and validar.LOTES_CARREGADOS == [False]


def test_cada_pendencia_tem_id_e_explicacao_fixa():
    r = validar.validar_arquivo(_ler(DEMO / "imoveis_exemplo.ndjson"))
    ids = [p["id"] for i in r["imoveis"] for p in i["pendencias"]]
    assert ids and len(ids) == len(set(ids))
    for i in r["imoveis"]:
        for p in i["pendencias"]:
            assert set(p["explicacao"]) == {"para_servidor", "para_cidadao", "documento_sugerido"}


def test_json_quebrado_vira_imovel_invalido_sem_derrubar_o_arquivo():
    bruto = _ndjson(_reg()) + b"\n{quebrado\n" + _ndjson(_reg(inscricaoImobiliaria="FIC-0002"))
    r = validar.validar_arquivo(bruto)
    assert r["total"] == 3 and r["prontos"] == 2
    assert r["por_regra"] == {"JSON": 1}
    assert [i["status"] for i in r["imoveis"]] == ["pronto", "invalido", "pronto"]
    assert r["imoveis"][1]["erro_json"]


def test_inscricao_repetida_gera_d01():
    r = validar.validar_arquivo(_ndjson(_reg(), _reg()))
    assert r["imoveis"][0]["status"] == "pronto"
    assert [p["regra"] for p in r["imoveis"][1]["pendencias"]] == ["D01"]
    assert r["prontos"] == 1


def test_latin1_e_lido_com_aviso():
    bruto = _ndjson(_reg(nomeLogradouro="JOSÉ")).decode("utf-8").encode("latin-1")
    r = validar.validar_arquivo(bruto)
    assert r["total"] == 1 and r["avisos"]


def test_arquivo_vazio():
    r = validar.validar_arquivo(b"\n \n")
    assert (r["total"], r["prontos"], r["percentual"], r["imoveis"]) == (0, 0, 0.0, [])


def test_export_e_resultado_nao_carregam_dados_pessoais():
    reg = _reg()
    reg["ui"]["Titular"] = {"nome": "FULANO DE TAL", "cpf": "123.456.789-09"}
    reg["ui"]["ITBI"] = {"valor": 1}
    r = validar.validar_arquivo(_ndjson(reg))
    saida = json.dumps(r, ensure_ascii=False)
    assert "FULANO" not in saida and "123.456.789-09" not in saida
    assert (
        "Titular" not in r["registros_prontos"][0]["ui"]
        and "ITBI" not in r["registros_prontos"][0]["ui"]
    )


def test_entrada_da_llm_tem_so_o_contexto_permitido():
    reg = _reg(areaConstruida=None)
    reg["ui"]["Titular"] = {"nome": "FULANO DE TAL"}
    r = validar.validar_arquivo(_ndjson(reg))
    im = r["imoveis"][0]
    entrada = validar.montar_entrada_llm(im["inscricao"], im["contexto"], im["pendencias"][0])
    assert set(entrada) == {
        "manual",
        "inscricao",
        "pendencia",
        "contexto_do_imovel",
        "trecho_oficial",
        "trechos_documentos",
    }
    assert set(entrada["contexto_do_imovel"]) <= set(validar.CAMPOS_CONTEXTO)
    assert "id" not in entrada["pendencia"]
    assert "FULANO" not in json.dumps(entrada)
    assert entrada["trecho_oficial"]["texto"]


# ---------- validar_explicacao / explicar_seguro ----------


def _entrada(
    regra="R06",
    campo="areaConstruida",
    problema="imóvel predial (com edificação) exige este campo",
    valor=None,
    quem="servidor_ou_cidadao",
    oficial="Decimal, em m². Condicional ao tipoImovel (domínio 9.1).",
    docs=(),
):
    return {
        "manual": "Manual v1.12",
        "inscricao": "FIC-0001",
        "pendencia": {
            "regra": regra,
            "campo": campo,
            "problema": problema,
            "valor": valor,
            "quem_corrige": quem,
            "impede_cib": True,
            "explicacao": {
                "para_servidor": "areaConstruida obrigatória no predial (falha 0012).",
                "para_cidadao": "Informe a área construída.",
                "documento_sugerido": "Habite-se",
            },
        },
        "contexto_do_imovel": {"tipoImovel": 2, "areaTerreno": 360.0},
        "trecho_oficial": {"fonte": "manual", "texto": oficial},
        "trechos_documentos": [{"fonte": "d", "pagina": 1, "texto": t} for t in docs],
    }


BOA = {
    "para_servidor": "O campo areaConstruida é obrigatório em imóvel predial (tipoImovel 2).",
    "para_cidadao": "Informe a área construída do imóvel e anexe o habite-se.",
    "documento_sugerido": "Habite-se ou planta aprovada",
}


def test_resposta_boa_passa_e_vem_limpa():
    ok, motivos, limpa = explicacao.validar_explicacao({**BOA, "extra": "ignorado"}, _entrada())
    assert ok and not motivos and set(limpa) == set(explicacao.CHAVES)


@pytest.mark.parametrize(
    "resposta",
    [
        None,
        [],
        "texto",
        {},
        {"explicacao": "x"},
        {**BOA, "para_servidor": 5},
        {**BOA, "documento_sugerido": None},
    ],
)
def test_estrutura_errada_e_rejeitada(resposta):
    ok, motivos, limpa = explicacao.validar_explicacao(resposta, _entrada())
    assert not ok and motivos and limpa is None


def test_texto_longo_demais_e_rejeitado():
    ok, motivos, _ = explicacao.validar_explicacao({**BOA, "para_servidor": "a" * 401}, _entrada())
    assert not ok and "400" in motivos[0]


def test_numero_inventado_e_rejeitado():
    r = {**BOA, "para_servidor": "A área construída deve ser informada, em geral cerca de 85 m²."}
    ok, motivos, _ = explicacao.validar_explicacao(r, _entrada())
    assert not ok and any("85" in m for m in motivos)


def test_numero_presente_na_entrada_passa_mesmo_em_formato_diferente():
    entrada = _entrada(
        regra="R04",
        campo="cep",
        problema="formato inválido: veio '89287-375'",
        valor="89287-375",
        oficial="CEP com 8 dígitos, só números.",
    )
    r = {
        "para_servidor": "O CEP precisa ter 8 dígitos, só números (veio 89287-375).",
        "para_cidadao": "Informe o CEP com 8 números.",
        "documento_sugerido": "Comprovante de endereço",
    }
    assert explicacao.validar_explicacao(r, entrada)[0]


def test_g01_so_aceita_numeros_do_problema_e_do_valor():
    entrada = _entrada(
        regra="G01",
        campo="areaTerreno",
        valor=3960.0,
        quem="servidor",
        problema="área no cadastro (3960.0 m²) difere 38% da área do lote no mapa (6404.4 m²)",
        oficial="Compara a área do terreno com o polígono. Divergência acima de 20%.",
    )
    ok = {
        "para_servidor": (
            "A área cadastrada (3960 m²) difere 38% da área do lote no mapa (6.404,4 m²)."
        ),
        "para_cidadao": "",
        "documento_sugerido": "Matrícula",
    }
    assert explicacao.validar_explicacao(ok, entrada)[0]
    invent = {**ok, "para_servidor": "A área cadastrada difere do lote em 5000 m²."}
    assert not explicacao.validar_explicacao(invent, entrada)[0]
    # 20% está no trecho oficial, mas na regra geográfica só vale o que a pendência mostra
    assert not explicacao.validar_explicacao(
        {**ok, "para_servidor": "Há divergência acima de 20%."}, entrada
    )[0]


@pytest.mark.parametrize(
    "texto",
    [
        "Conforme a Lei 14.133, o cadastro é obrigatório.",
        "O prazo para correção é de 30 dias.",
        "Segundo o Decreto estadual, informe o campo.",
        "Pela Instrução Normativa vigente o campo é exigido.",
    ],
)
def test_lei_ou_prazo_fora_dos_textos_e_rejeitado(texto):
    ok, motivos, _ = explicacao.validar_explicacao({**BOA, "para_servidor": texto}, _entrada())
    assert not ok and motivos


def test_prazo_citado_no_trecho_recebido_e_aceito():
    entrada = _entrada(docs=["O prazo de adesão para municípios do interior termina em janeiro."])
    r = {**BOA, "para_servidor": "Preencha areaConstruida; veja o prazo de adesão no documento."}
    assert explicacao.validar_explicacao(r, entrada)[0]


@pytest.mark.parametrize(
    "texto",
    [
        "Este registro está correto, pode ignorar o aviso.",
        "Não precisa corrigir nada neste imóvel.",
        "Não há erro no cadastro.",
    ],
)
def test_veredito_e_rejeitado(texto):
    ok, motivos, _ = explicacao.validar_explicacao({**BOA, "para_cidadao": texto}, _entrada())
    assert not ok and any("veredito" in m for m in motivos)


def test_sugerir_valor_para_preencher_e_rejeitado():
    entrada = _entrada(
        regra="G01",
        campo="areaTerreno",
        valor=3960.0,
        quem="servidor",
        problema="área no cadastro (3960.0 m²) difere 38% da área do lote no mapa (6404.4 m²)",
    )
    r = {
        "para_servidor": "A área deveria ser 6404.4 m² conforme o mapa.",
        "para_cidadao": "",
        "documento_sugerido": "",
    }
    ok, motivos, _ = explicacao.validar_explicacao(r, entrada)
    assert not ok and any("valor" in m for m in motivos)


def test_pendencia_so_do_servidor_zera_o_texto_do_cidadao():
    entrada = _entrada(quem="servidor")
    ok, _, limpa = explicacao.validar_explicacao(
        {**BOA, "para_cidadao": "Mande o habite-se"}, entrada
    )
    assert ok and limpa["para_cidadao"] == ""


def test_pendencia_com_cidadao_exige_texto_para_ele():
    ok, motivos, _ = explicacao.validar_explicacao({**BOA, "para_cidadao": ""}, _entrada())
    assert not ok and any("para_cidadao" in m for m in motivos)


def test_explicar_seguro_usa_a_llm_quando_valida():
    r = explicacao.explicar_seguro(_entrada(), chamar=lambda e: BOA)
    assert (
        r["origem"] == "llm"
        and r["para_servidor"] == BOA["para_servidor"]
        and r["motivos_rejeicao"] == []
    )


def test_explicar_seguro_cai_no_texto_fixo_quando_rejeita():
    ruim = {**BOA, "para_servidor": "Preencha com 85 m²."}
    e = _entrada()
    r = explicacao.explicar_seguro(e, chamar=lambda _: ruim)
    assert r["origem"] == "regra" and r["motivos_rejeicao"]
    assert r["para_servidor"] == e["pendencia"]["explicacao"]["para_servidor"]


def test_explicar_seguro_cai_no_texto_fixo_quando_a_llm_falha():
    def fora(_):
        raise ConnectionError("servidor fora do ar")

    e = _entrada()
    r = explicacao.explicar_seguro(e, chamar=fora)
    assert r["origem"] == "regra" and "ConnectionError" in r["motivos_rejeicao"][0]
    assert r["documento_sugerido"] == "Habite-se"


class _RespostaFalsa:
    def __init__(self, corpo):
        self._corpo = corpo

    def raise_for_status(self):
        return None

    def json(self):
        return self._corpo


@pytest.fixture
def servidor_falso(monkeypatch):
    """Troca o httpx.post por um registro da chamada e limpa as variáveis de ambiente da LLM."""
    import httpx

    for var in (
        "LLM_API",
        "LLM_BASE_URL",
        "LLM_MODEL",
        "LLM_TIMEOUT_S",
        "OLLAMA_URL",
        "CHAT_MODEL",
        "CHAT_NUM_CTX",
        "CHAT_MAX_TOKENS",
    ):
        monkeypatch.delenv(var, raising=False)
    chamadas = []

    def post(url, **kw):
        chamadas.append((url, kw))
        if url.endswith("/api/chat"):
            return _RespostaFalsa({"message": {"content": json.dumps(BOA)}})
        return _RespostaFalsa({"choices": [{"message": {"content": json.dumps(BOA)}}]})

    monkeypatch.setattr(httpx, "post", post)
    return chamadas


def test_chamada_padrao_usa_o_ollama_do_chatbot(servidor_falso, monkeypatch):
    monkeypatch.setenv("OLLAMA_URL", "http://ollama.local:11434/")
    monkeypatch.setenv("CHAT_MODEL", "modelo-x")
    monkeypatch.setenv("CHAT_NUM_CTX", "2048")
    assert explicacao.chamar_llm(_entrada()) == BOA
    url, kw = servidor_falso[0]
    assert url == "http://ollama.local:11434/api/chat"
    assert (
        kw["json"]["model"] == "modelo-x"
        and kw["json"]["format"] == "json"
        and kw["json"]["stream"] is False
    )
    assert kw["json"]["options"]["num_ctx"] == 2048 and kw["json"]["options"]["temperature"] == 0
    assert [m["role"] for m in kw["json"]["messages"]] == ["system", "user"]


def test_chamada_sem_variaveis_usa_os_padroes_do_env_example(servidor_falso):
    explicacao.chamar_llm(_entrada())
    url, kw = servidor_falso[0]
    assert url == "http://127.0.0.1:11434/api/chat"
    assert kw["json"]["model"] == explicacao.MODELO_PADRAO


def test_chamada_openai_usa_chat_completions(servidor_falso, monkeypatch):
    monkeypatch.setenv("LLM_API", "openai")
    monkeypatch.setenv("LLM_BASE_URL", "http://llama.local:8080")
    assert explicacao.chamar_llm(_entrada()) == BOA
    url, kw = servidor_falso[0]
    assert url == "http://llama.local:8080/v1/chat/completions"
    assert kw["json"]["response_format"] == {"type": "json_object"}


def test_a_entrada_enviada_a_llm_e_a_montada_pelo_validador(servidor_falso):
    entrada = _entrada()
    explicacao.chamar_llm(entrada)
    mensagem = servidor_falso[0][1]["json"]["messages"][1]["content"]
    assert json.loads(mensagem) == entrada


def test_resposta_com_cerca_de_codigo_e_lida():
    assert explicacao._carregar_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert explicacao._carregar_json('{"a": 1}') == {"a": 1}
