"""Pre-validador no Neo4j real: grafo isolado, indice espacial e historico de correcoes.

Cada teste cria uma importacao propria e a apaga ao final; nenhum
``:Documento``/``:Chunk`` do RAG e tocado.
"""

import pytest

from backend.sinter.modelos import ConflitoCorrecao
from backend.sinter.regras import ConjuntoRegras
from backend.sinter.repositorio import RepositorioSinter
from backend.sinter.servico import ArquivoRecebido, ServicoSinter
from testes.unit.sinter_falsos import cadastro_sem_area, ler_amostra

ALVO = "01.02.0018.0545.001"


@pytest.fixture
def repositorio(driver, config_neo4j):
    repo = RepositorioSinter(driver, database=config_neo4j.database)
    repo.criar_esquema()
    return repo


@pytest.fixture
def importacao(repositorio):
    servico = ServicoSinter(repositorio, ConjuntoRegras.carregar())
    resumo = servico.importar(
        ArquivoRecebido("copia.csv", cadastro_sem_area(ALVO)),
        ArquivoRecebido("lotes.geojson", ler_amostra("lotes.geojson")),
        ArquivoRecebido("original.csv", ler_amostra("cadastro_imobiliario.csv")),
    )
    yield servico, resumo["id"]
    repositorio.remover_importacao(resumo["id"])


def test_grava_e_le_com_rotulos_proprios(importacao, driver, config_neo4j):
    servico, imp = importacao
    dados = servico.listar(imp)
    assert dados["contadores"]["imoveis"] == 10 and dados["contadores"]["lotes"] == 10
    alvo = next(i for i in dados["imoveis"] if i["identificador"] == ALVO)
    assert alvo["campos"]["geolot"] == "01.02.0018.0545"  # texto preservado
    assert "PRED-001" in [p["id"] for p in alvo["pendencias"]]
    assert alvo["referencia"] == {"fonte": "original.csv", "linha": 10}
    contagem = driver.execute_query(
        "MATCH (m:Imovel {importacao_id: $id}) WHERE m:Documento OR m:Chunk RETURN count(m) AS n",
        parameters_={"id": imp},
        database_=config_neo4j.database,
    ).records[0]["n"]
    assert contagem == 0


def test_indice_espacial_dos_lotes(importacao, driver, config_neo4j):
    servico, imp = importacao
    indices = driver.execute_query(
        "SHOW INDEXES YIELD name, type WHERE name = 'lote_centro' RETURN type",
        database_=config_neo4j.database,
    ).records
    assert indices and indices[0]["type"] == "POINT"
    vizinhos = servico.repositorio.vizinhos(imp, ALVO, raio_m=50_000, limite=3)
    assert len(vizinhos) == 3
    assert vizinhos == sorted(vizinhos, key=lambda v: v["distancia_m"])


def test_correcao_revalida_e_guarda_os_dois_valores(importacao):
    servico, imp = importacao
    r = servico.corrigir(imp, ALVO, "area_construida", "426.64", "original.csv, linha 10")
    assert r["resolvidas"] == ["PRED-001"]
    alvo = next(i for i in servico.listar(imp)["imoveis"] if i["identificador"] == ALVO)
    assert alvo["campos"]["area_construida"] == "426.64"
    assert [(c["valor_anterior"], c["valor_novo"], c["fonte"]) for c in alvo["correcoes"]] == [
        ("", "426.64", "original.csv, linha 10")
    ]
    with pytest.raises(ConflitoCorrecao):
        servico.repositorio.registrar_correcao(
            imp, ALVO, "area_construida", "", "1", "x", "", "pendente", "pendente"
        )
