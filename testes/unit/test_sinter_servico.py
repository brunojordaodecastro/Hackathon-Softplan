"""Testes do servico e do assistente do pre-validador, com repositorio e modelo falsos.

Segue o teste de ponta a ponta da especificacao: copia do CSV sem a area
construida de uma unidade predial, original preservado como evidencia,
correcao confirmada e revalidacao.
"""

import pytest

from backend.sinter.assistente import RECUSA, AssistenteSinter, tema_juridico
from backend.sinter.modelos import ConflitoCorrecao
from backend.sinter.regras import ConjuntoRegras
from backend.sinter.servico import ArquivoRecebido, ErroSinter, NaoEncontrado, ServicoSinter
from testes.unit.sinter_falsos import (
    ChatFalso,
    RepositorioMemoria,
    cadastro_sem_area,
    ler_amostra,
)

ALVO = "01.02.0018.0545.001"


@pytest.fixture
def servico():
    return ServicoSinter(RepositorioMemoria(), ConjuntoRegras.carregar())


@pytest.fixture
def importacao(servico):
    resumo = servico.importar(
        ArquivoRecebido("cadastro_copia.csv", cadastro_sem_area(ALVO)),
        ArquivoRecebido("lotes.geojson", ler_amostra("lotes.geojson")),
        ArquivoRecebido("cadastro_original.csv", ler_amostra("cadastro_imobiliario.csv")),
    )
    return resumo["id"]


def imovel(dados, identificador):
    return next(i for i in dados["imoveis"] if i["identificador"] == identificador)


def test_importacao_cruza_por_geolot_e_valida(servico, importacao):
    dados = servico.listar(importacao)
    assert dados["contadores"]["imoveis"] == 10 and dados["contadores"]["lotes"] == 10
    assert dados["importacao"]["versao_regras"] == "sinter-urbano-recorte-v1"
    assert {"cep", "nome_logradouro"} <= set(dados["importacao"]["nao_verificados"])
    oeste, sul, leste, norte = dados["extensao"]
    assert oeste < leste and sul < norte
    assert len(dados["mapa"]["features"]) == 10

    alvo = imovel(dados, ALVO)
    assert alvo["enquadramento"]["natureza"] == "predial"
    p = next(p for p in alvo["pendencias"] if p["id"] == "PRED-001")
    assert p == p | {
        "campo": "area_construida",
        "valor_observado": "",
        "regra": "PRED-001",
        "severidade": "erro",
        "categoria": "cadastral",
    }
    assert p["fonte"]["titulo"].startswith("Manual do Sinter") and p["fonte"]["trecho"]
    assert alvo["mapa"]["bbox"] and alvo["mapa"]["tem_geometria"]
    assert alvo["referencia"] == {"fonte": "cadastro_original.csv", "linha": 10}


def test_terreno_que_atende_ao_recorte_passou_nas_regras_testadas(servico, importacao):
    terreno = imovel(servico.listar(importacao), "01.01.0003.0096")
    assert terreno["status"] == "passou"
    assert terreno["status_rotulo"] == "Passou nas regras testadas"
    assert [p["id"] for p in terreno["pendencias"]] == ["TERR-004"]  # aviso nao bloqueia


def test_unidades_sem_tipo_arquitetonico_ficam_pendentes(servico, importacao):
    unidades = [
        i for i in servico.listar(importacao)["imoveis"] if i["campos"]["tipo_cadastro"] == "2"
    ]
    assert len(unidades) == 5
    assert all(any(p["id"] == "PRED-002" for p in u["pendencias"]) for u in unidades)


def test_explicacao_sugere_o_valor_da_evidencia_com_a_fonte(servico, importacao):
    chat = ChatFalso()
    r = AssistenteSinter(servico, chat).explicar(importacao, ALVO, "PRED-001")
    assert r.valor_sugerido == "426.64"
    assert r.fonte_sugestao == "cadastro_original.csv, linha 10"
    assert r.dado_a_confirmar is None and "426.64" in r.proxima_acao
    assert r.fonte["titulo"].startswith("Manual do Sinter")
    assert r.explicacao == chat.texto and r.modelo == "modelo-falso"
    prompt = chat.chamadas[0][1]["content"]
    assert "[F1]" in prompt and "[E1]" in prompt and "area_construida = 426.64" in prompt


def test_sem_evidencia_indica_o_dado_a_confirmar(servico, importacao):
    r = AssistenteSinter(servico, ChatFalso()).explicar(importacao, ALVO, "PRED-002")
    assert r.valor_sugerido is None
    assert r.dado_a_confirmar == "Tipo arquitetônico (tpArquitetonico)"


def test_modelo_fora_do_ar_usa_o_texto_da_regra(servico, importacao):
    r = AssistenteSinter(servico, ChatFalso(falhar=True)).explicar(importacao, ALVO, "PRED-001")
    assert r.modelo is None and "Área construída ausente" in r.explicacao
    assert r.valor_sugerido == "426.64" and r.avisos


def test_pendencia_inexistente(servico, importacao):
    with pytest.raises(NaoEncontrado):
        AssistenteSinter(servico, ChatFalso()).explicar(importacao, ALVO, "TERR-002")


def test_correcao_resolve_a_pendencia_e_guarda_o_historico(servico, importacao):
    r = servico.corrigir(importacao, ALVO, "area_construida", "426.64", "cadastro_original.csv")
    assert r["resolvidas"] == ["PRED-001"] and r["novas"] == []
    assert r["correcao"] | {"id": None, "criada_em": None} == {
        "id": None,
        "criada_em": None,
        "campo": "area_construida",
        "valor_anterior": "",
        "valor_novo": "426.64",
        "fonte": "cadastro_original.csv",
        "observacao": "",
        "status_antes": "pendente",
        "status_depois": "pendente",  # PRED-002 (tipo arquitetonico) continua
    }
    alvo = imovel(servico.listar(importacao), ALVO)
    assert "PRED-001" not in [p["id"] for p in alvo["pendencias"]]
    assert alvo["campos"]["area_construida"] == "426.64"
    assert [(c["valor_anterior"], c["valor_novo"]) for c in alvo["correcoes"]] == [("", "426.64")]


def test_correcao_de_campo_que_nao_existia_no_arquivo(servico, importacao):
    servico.corrigir(importacao, ALVO, "area_construida", "426.64", "ficha")
    r = servico.corrigir(importacao, ALVO, "tipo_arquitetonico", "02", "ficha da edificação")
    assert r["correcao"]["valor_anterior"] is None
    assert r["imovel"]["status"] == "passou" and r["resolvidas"] == ["PRED-002"]


@pytest.mark.parametrize(
    ("campo", "fonte"),
    [("inscricao_imobiliaria", "x"), ("geolot", "x"), ("qualquer", "x"), ("area_construida", " ")],
)
def test_correcao_invalida(servico, importacao, campo, fonte):
    with pytest.raises(ErroSinter):
        servico.corrigir(importacao, ALVO, campo, "1", fonte)


def test_correcao_concorrente_e_rejeitada(servico, importacao):
    repo = servico.repositorio
    original = repo.registrar_correcao

    def outro_servidor_antes(*args):
        repo.imoveis[(importacao, ALVO)].campos["area_construida"] = "999"
        return original(*args)

    repo.registrar_correcao = outro_servidor_antes
    with pytest.raises(ConflitoCorrecao):
        servico.corrigir(importacao, ALVO, "area_construida", "426.64", "ficha")


def test_pergunta_juridica_usa_regras_e_localizacao(servico, importacao):
    chat = ChatFalso(texto="O CIB é atribuído pelo Sinter [F1].")
    r = AssistenteSinter(servico, chat).perguntar(importacao, ALVO, "O que impede o CIB?")
    assert "jurídico e normativo" in chat.chamadas[0][0]["content"]
    assert r.resposta == "O CIB é atribuído pelo Sinter [F1]."
    tipos = {c.tipo for c in r.contexto}
    assert {"regra", "localizacao"} <= tipos
    assert any("Índice espacial" in c.fonte for c in r.contexto)


@pytest.mark.parametrize(
    "pergunta",
    ["Qual a receita de bolo de cenoura?", "Quem ganhou o jogo ontem?", "Me conte uma piada"],
)
def test_pergunta_fora_do_tema_juridico_nao_chega_ao_modelo(servico, importacao, pergunta):
    chat = ChatFalso()
    r = AssistenteSinter(servico, chat).perguntar(importacao, ALVO, pergunta)
    assert r.resposta == RECUSA and chat.chamadas == []


@pytest.mark.parametrize(
    "pergunta",
    [
        "Por que este imóvel ainda não recebe o CIB?",
        "Qual lei obriga informar o CEP?",
        "A matrícula precisa estar averbada?",
        "Como corrijo a área construída?",
    ],
)
def test_tema_juridico_reconhece_perguntas_validas(pergunta):
    assert tema_juridico(pergunta)


def test_recusa_seguida_de_resposta_vale_so_a_recusa(servico, importacao):
    chat = ChatFalso(texto=f"{RECUSA} Mas a receita leva cenoura.")
    r = AssistenteSinter(servico, chat).perguntar(importacao, ALVO, "Qual a lei do imóvel?")
    assert r.resposta == RECUSA


def test_importacao_ou_imovel_inexistente(servico, importacao):
    with pytest.raises(NaoEncontrado):
        servico.listar("nao-existe")
    with pytest.raises(NaoEncontrado):
        servico.obter(importacao, "nao-existe")


def test_csv_sem_colunas_obrigatorias_e_rejeitado(servico):
    with pytest.raises(ErroSinter, match="obrigatorias"):
        servico.importar(
            ArquivoRecebido("x.csv", b"geolot,area\n1,2\n"),
            ArquivoRecebido("lotes.geojson", ler_amostra("lotes.geojson")),
        )
