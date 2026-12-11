"""Dubles do pre-validador para os testes unitarios (sem Neo4j e sem Ollama)."""

import uuid
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

from backend.chatbot.ollama import ErroChat, RespostaChat
from backend.sinter.modelos import ConflitoCorrecao, Correcao, ImovelArmazenado

AMOSTRA = Path(__file__).resolve().parent.parent / "dados" / "sinter"
"""Amostra publica de Sao Bento do Sul (SC) que acompanha a especificacao."""


def ler_amostra(nome):
    return (AMOSTRA / nome).read_bytes()


def cadastro_sem_area(inscricao="01.02.0018.0545.001"):
    """Copia do CSV original com a area construida da unidade apagada."""
    linhas = ler_amostra("cadastro_imobiliario.csv").decode("utf-8").splitlines()
    cabecalho = linhas[0].split(",")
    i_insc, i_area = cabecalho.index("inscricao_imobiliaria"), cabecalho.index("area_construida")
    saida = [linhas[0]]
    for linha in linhas[1:]:
        valores = linha.split(",")
        if valores[i_insc] == inscricao:
            valores[i_area] = ""
        saida.append(",".join(valores))
    return ("\n".join(saida) + "\n").encode("utf-8")


class RepositorioMemoria:
    """Implementa a interface do repositorio em memoria, com as mesmas regras do Neo4j."""

    def __init__(self):
        self.importacoes = {}
        self.imoveis = {}
        self.lotes = {}

    def salvar_importacao(self, imp):
        self.importacoes[imp.id] = {
            "id": imp.id,
            "criada_em": datetime.now(UTC).isoformat(),
            "arquivo_cadastro": imp.arquivo_cadastro,
            "arquivo_lotes": imp.arquivo_lotes,
            "arquivo_referencia": imp.arquivo_referencia,
            "versao_regras": imp.versao_regras,
            "municipio": imp.municipio,
            "colunas": imp.colunas,
            "avisos": imp.avisos,
            "n_imoveis": len(imp.linhas),
            "n_lotes": len(imp.lotes),
        }
        self.lotes[imp.id] = sorted(imp.lotes, key=lambda lote: lote.geolot)
        por_geolot = {lote.geolot: lote for lote in imp.lotes}
        for linha in imp.linhas:
            self.imoveis[(imp.id, linha.identificador)] = ImovelArmazenado(
                linha.identificador,
                linha.linha,
                list(imp.colunas),
                dict(linha.campos),
                linha.duplicada,
                por_geolot.get(linha.campos.get("geolot", "")),
                imp.referencias.get(linha.identificador),
                [],
            )

    def obter_importacao(self, importacao_id):
        dados = self.importacoes.get(importacao_id)
        return dict(dados) if dados else None

    def listar_imoveis(self, importacao_id):
        return sorted(
            (m for (i, _), m in self.imoveis.items() if i == importacao_id), key=lambda m: m.linha
        )

    def obter_imovel(self, importacao_id, identificador):
        return self.imoveis.get((importacao_id, identificador))

    def listar_lotes(self, importacao_id):
        return list(self.lotes.get(importacao_id, []))

    def registrar_correcao(
        self,
        importacao_id,
        identificador,
        campo,
        valor_esperado,
        valor_novo,
        fonte,
        observacao,
        status_antes,
        status_depois,
    ):
        imovel = self.imoveis.get((importacao_id, identificador))
        atual = imovel.campos.get(campo) if imovel and campo in imovel.colunas else None
        if imovel is None or atual != valor_esperado:
            raise ConflitoCorrecao("mudou")
        correcao = Correcao(
            str(uuid.uuid4()),
            campo,
            valor_esperado,
            valor_novo,
            fonte,
            observacao,
            status_antes,
            status_depois,
            datetime.now(UTC).isoformat(),
        )
        colunas = imovel.colunas if campo in imovel.colunas else [*imovel.colunas, campo]
        self.imoveis[(importacao_id, identificador)] = replace(
            imovel,
            colunas=colunas,
            campos={**imovel.campos, campo: valor_novo},
            correcoes=[*imovel.correcoes, correcao],
        )
        return correcao

    def vizinhos(self, importacao_id, identificador, raio_m=200.0, limite=5):
        return [{"geolot": "01.02.0019.0915", "distancia_m": 120.0, "imoveis": ["x"]}]


class ChatFalso:
    """Modelo de chat que grava as mensagens e devolve um texto fixo."""

    def __init__(
        self, texto="A área construída é obrigatória para imóvel predial [F1].", falhar=False
    ):
        self.texto, self.falhar = texto, falhar
        self.modelo = "modelo-falso"
        self.chamadas = []

    def online(self):
        return not self.falhar

    def conversar(self, mensagens, num_ctx, max_tokens, temperatura, modelo=None):
        self.chamadas.append(list(mensagens))
        if self.falhar:
            raise ErroChat("ollama fora")
        return RespostaChat(self.texto, self.modelo, 10, 10, "stop", 0.1)
