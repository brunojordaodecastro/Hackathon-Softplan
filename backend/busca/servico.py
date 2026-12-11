"""Servico de busca: recuperacao hibrida no Neo4j + rerank em cascata.

Fluxo de :meth:`ServicoBusca.buscar`::

    pergunta
      |-- embedding (Qwen3-Embedding-8B) --> busca vetorial  (top candidatos)
      '-- termos (Lucene) ----------------> busca BM25       (top candidatos)
                       |
                fusao RRF -> ``candidatos`` chunks (padrao 100)
                       |
      reranker rapido 0.6B -> ``top_rapido`` chunks (padrao 20)
                       |
      reranker denso 8B    -> ``top_final`` chunks  (padrao 10) -> agente

Se um servico estiver fora do ar, a busca continua com o que estiver
disponivel e registra o motivo em :attr:`ResultadoBusca.avisos`:

* embedding fora: so BM25;
* reranker rapido fora: o denso recebe os ``top_rapido`` melhores do RRF;
* reranker denso fora: vale a ordem do rapido;
* os dois fora: vale a ordem do RRF.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Protocol

from backend.busca.config import ConfigBusca
from backend.busca.fusao import fundir_rrf
from dados.modelos import ChunkEncontrado

log = logging.getLogger(__name__)


class Buscador(Protocol):
    """Interface minima da camada de dados usada pelo servico."""

    def total_chunks(self) -> int:
        """Quantidade de chunks no banco."""
        ...

    def buscar_vetorial(self, vetor: list[float], k: int) -> list[ChunkEncontrado]:
        """Top ``k`` chunks por similaridade vetorial."""
        ...

    def buscar_textual(self, consulta: str, k: int) -> list[ChunkEncontrado]:
        """Top ``k`` chunks por BM25."""
        ...


class GeradorEmbedding(Protocol):
    """Interface minima do cliente de embedding usada pelo servico."""

    def online(self) -> bool:
        """Indica se o servidor esta no ar."""
        ...

    def gerar(self, textos: Sequence[str]) -> list[list[float]]:
        """Um vetor por texto."""
        ...


class Reranker(Protocol):
    """Interface minima de reranker usada pelo servico."""

    nome: str

    def online(self) -> bool:
        """Indica se o servidor esta no ar."""
        ...

    def reranquear(
        self, pergunta: str, documentos: Sequence[str], top_n: int | None = None
    ) -> list[tuple[int, float]]:
        """Pares ``(indice, nota)`` em ordem decrescente de nota."""
        ...


@dataclass(frozen=True)
class ChunkRanqueado:
    """Chunk entregue ao agente, com as pontuacoes de cada etapa.

    Attributes
    ----------
    posicao : int
        Posicao final, comecando em 1 (1 = mais relevante).
    id : str
        Identificador do chunk.
    documento_id : str
        ``id`` do documento de origem.
    documento_nome : str or None
        Nome do arquivo de origem, para citar a fonte.
    indice : int
        Posicao do chunk dentro do documento.
    texto : str
        Texto do chunk.
    n_tokens : int
        Tokens do chunk.
    score_vetorial : float or None
        Similaridade da busca vetorial; ``None`` se o chunk veio so do BM25.
    score_bm25 : float or None
        Pontuacao BM25; ``None`` se o chunk veio so da busca vetorial.
    score_rrf : float
        Pontuacao da fusao RRF.
    score_rerank_rapido : float or None
        Nota do reranker 0.6B; ``None`` se a etapa nao rodou.
    score_rerank_denso : float or None
        Nota do reranker 8B; ``None`` se a etapa nao rodou.
    """

    posicao: int
    id: str
    documento_id: str
    documento_nome: str | None
    indice: int
    texto: str = field(repr=False)
    n_tokens: int
    score_vetorial: float | None
    score_bm25: float | None
    score_rrf: float
    score_rerank_rapido: float | None = None
    score_rerank_denso: float | None = None


@dataclass
class ResultadoBusca:
    """Resultado completo de uma busca.

    Attributes
    ----------
    pergunta : str
        Pergunta recebida.
    chunks : list of ChunkRanqueado
        Ate ``top_final`` chunks, do mais para o menos relevante.
    n_candidatos : int
        Chunks recuperados do Neo4j antes do rerank.
    etapas : list of str
        Etapas executadas, em ordem (``"vetorial"``, ``"bm25"``, ``"rrf"``,
        ``"rerank_rapido"``, ``"rerank_denso"``).
    avisos : list of str
        Servicos fora do ar ou falhas que fizeram a busca degradar.
    tempos_s : dict of str to float
        Duracao de cada etapa, em segundos.
    rerank_denso_ativo : bool
        ``False`` quando a configuracao desliga o reranker 8B (modo demo).
    """

    pergunta: str
    chunks: list[ChunkRanqueado] = field(default_factory=list)
    n_candidatos: int = 0
    etapas: list[str] = field(default_factory=list)
    avisos: list[str] = field(default_factory=list)
    tempos_s: dict[str, float] = field(default_factory=dict)
    rerank_denso_ativo: bool = True

    @property
    def completa(self) -> bool:
        """``True`` se a busca rodou todas as etapas configuradas sem degradar."""
        esperadas = {"vetorial", "bm25", "rerank_rapido"}
        if self.rerank_denso_ativo:
            esperadas.add("rerank_denso")
        return not self.avisos and esperadas <= set(self.etapas)


@dataclass
class _Candidato:
    """Estado interno de um candidato ao longo da cascata."""

    chunk: ChunkEncontrado
    score_vetorial: float | None = None
    score_bm25: float | None = None
    score_rrf: float = 0.0
    score_rapido: float | None = None
    score_denso: float | None = None


class ServicoBusca:
    """Recupera do Neo4j os chunks mais relevantes para uma pergunta.

    Parameters
    ----------
    buscador : Buscador
        Normalmente um :class:`~dados.busca.BuscadorChunks`.
    embedding : GeradorEmbedding
        Normalmente um :class:`~backend.ingestao.embeddings.ClienteEmbedding`.
    rerank_rapido : Reranker
        Reranker leve (Qwen3-Reranker-0.6B), usado como primeiro filtro.
    rerank_denso : Reranker
        Reranker pesado (Qwen3-Reranker-8B), usado na ordenacao final.
    config : ConfigBusca or None, optional
        Tamanhos da cascata e instrucao de consulta. ``None`` usa os padroes.
    """

    def __init__(
        self,
        buscador: Buscador,
        embedding: GeradorEmbedding,
        rerank_rapido: Reranker,
        rerank_denso: Reranker,
        config: ConfigBusca | None = None,
    ) -> None:
        self._buscador = buscador
        self._embedding = embedding
        self._rapido = rerank_rapido
        self._denso = rerank_denso
        self.config = config or ConfigBusca()

    def status_servicos(self) -> dict[str, bool]:
        """Verifica quais servicos de modelo estao no ar.

        Returns
        -------
        dict of str to bool
            Chaves ``"embedding"``, ``"rerank_rapido"`` e, se o reranker 8B
            estiver ativo na configuracao, ``"rerank_denso"``.
        """
        status = {
            "embedding": self._embedding.online(),
            "rerank_rapido": self._rapido.online(),
        }
        if self.config.usar_rerank_denso:
            status["rerank_denso"] = self._denso.online()
        return status

    def buscar(self, pergunta: str) -> ResultadoBusca:
        """Executa a busca completa e devolve os chunks para o agente.

        Parameters
        ----------
        pergunta : str
            Pergunta do usuario.

        Returns
        -------
        ResultadoBusca
            Ate ``config.top_final`` chunks ordenados por relevancia, mais as
            etapas executadas, avisos e tempos. Se o banco nao tiver chunks,
            ``chunks`` vem vazio e ha um aviso.

        Raises
        ------
        ValueError
            Se a pergunta for vazia.
        neo4j.exceptions.Neo4jError
            Se o Neo4j falhar (sem o banco nao ha como buscar).
        """
        if not pergunta.strip():
            raise ValueError("pergunta vazia")
        usar_denso = self.config.usar_rerank_denso
        resultado = ResultadoBusca(pergunta=pergunta, rerank_denso_ativo=usar_denso)
        if self._buscador.total_chunks() == 0:
            resultado.avisos.append("O banco nao tem chunks; ingira documentos antes de buscar.")
            return resultado

        status = self.status_servicos()
        candidatos = self._recuperar(pergunta, status["embedding"], resultado)
        resultado.n_candidatos = len(candidatos)
        candidatos = self._etapa_rerank(
            "rerank_rapido",
            self._rapido,
            status["rerank_rapido"],
            pergunta,
            candidatos,
            self.config.top_rapido if usar_denso else self.config.top_final,
            resultado,
        )
        if usar_denso:
            candidatos = self._etapa_rerank(
                "rerank_denso",
                self._denso,
                status["rerank_denso"],
                pergunta,
                candidatos[: self.config.top_rapido],
                self.config.top_final,
                resultado,
            )
        resultado.chunks = [
            _para_saida(pos, c) for pos, c in enumerate(candidatos[: self.config.top_final], 1)
        ]
        return resultado

    def _recuperar(
        self, pergunta: str, embedding_online: bool, resultado: ResultadoBusca
    ) -> list[_Candidato]:
        """Busca vetorial + BM25 no Neo4j e fusao RRF.

        Parameters
        ----------
        pergunta : str
            Pergunta do usuario.
        embedding_online : bool
            Se ``False``, pula a busca vetorial.
        resultado : ResultadoBusca
            Recebe etapas, avisos e tempos.

        Returns
        -------
        list of _Candidato
            Ate ``config.candidatos`` candidatos em ordem de RRF.
        """
        k = self.config.candidatos
        listas: list[list[ChunkEncontrado]] = []
        por_id: dict[str, _Candidato] = {}

        if embedding_online:
            inicio = time.perf_counter()
            try:
                vetor = self._embedding.gerar([self._formatar_consulta(pergunta)])[0]
                vetoriais = self._buscador.buscar_vetorial(vetor, k)
                listas.append(vetoriais)
                for c in vetoriais:
                    por_id.setdefault(c.id, _Candidato(c)).score_vetorial = c.score
                resultado.etapas.append("vetorial")
            except Exception as erro:  # noqa: BLE001 - degrada para BM25
                log.warning("Busca vetorial falhou: %s", erro)
                resultado.avisos.append(
                    f"Busca vetorial falhou ({type(erro).__name__}); usando so BM25."
                )
            resultado.tempos_s["vetorial"] = time.perf_counter() - inicio
        else:
            resultado.avisos.append("Servidor de embedding fora do ar; usando so BM25.")

        inicio = time.perf_counter()
        textuais = self._buscador.buscar_textual(pergunta, k)
        listas.append(textuais)
        for c in textuais:
            por_id.setdefault(c.id, _Candidato(c)).score_bm25 = c.score
        resultado.etapas.append("bm25")
        resultado.tempos_s["bm25"] = time.perf_counter() - inicio

        fundidos = fundir_rrf([[c.id for c in lista] for lista in listas], k=self.config.rrf_k)
        resultado.etapas.append("rrf")
        candidatos = []
        for chunk_id, score in fundidos[:k]:
            candidato = por_id[chunk_id]
            candidato.score_rrf = score
            candidatos.append(candidato)
        return candidatos

    def _etapa_rerank(
        self,
        etapa: str,
        reranker: Reranker,
        online: bool,
        pergunta: str,
        candidatos: list[_Candidato],
        manter: int,
        resultado: ResultadoBusca,
    ) -> list[_Candidato]:
        """Aplica um reranker aos candidatos, ou mantem a ordem se ele falhar.

        Parameters
        ----------
        etapa : {"rerank_rapido", "rerank_denso"}
            Nome da etapa; define em qual campo a nota e gravada.
        reranker : Reranker
            Cliente do modelo.
        online : bool
            Resultado do health check feito no inicio da busca.
        pergunta : str
            Pergunta do usuario.
        candidatos : list of _Candidato
            Candidatos na ordem atual.
        manter : int
            Quantos candidatos manter apos a etapa.
        resultado : ResultadoBusca
            Recebe etapas, avisos e tempos.

        Returns
        -------
        list of _Candidato
            Ate ``manter`` candidatos. Na ordem do reranker se ele rodou; na
            ordem recebida se ele estiver fora do ar ou falhar.
        """
        if not candidatos:
            return candidatos
        if not online:
            resultado.avisos.append(f"Reranker {reranker.nome} fora do ar; etapa {etapa} pulada.")
            return candidatos[:manter]
        inicio = time.perf_counter()
        try:
            pares = reranker.reranquear(pergunta, [c.chunk.texto for c in candidatos], top_n=manter)
        except Exception as erro:  # noqa: BLE001 - degrada para a ordem anterior
            log.warning("Reranker %s falhou: %s", reranker.nome, erro)
            resultado.avisos.append(
                f"Reranker {reranker.nome} falhou ({type(erro).__name__}); etapa {etapa} pulada."
            )
            return candidatos[:manter]
        finally:
            resultado.tempos_s[etapa] = time.perf_counter() - inicio
        saida = []
        for indice, nota in pares:
            candidato = candidatos[indice]
            if etapa == "rerank_rapido":
                candidato.score_rapido = nota
            else:
                candidato.score_denso = nota
            saida.append(candidato)
        resultado.etapas.append(etapa)
        return saida

    def _formatar_consulta(self, pergunta: str) -> str:
        r"""Aplique a instrucao de consulta do Qwen3-Embedding a pergunta.

        Parameters
        ----------
        pergunta : str
            Pergunta do usuario.

        Returns
        -------
        str
            ``"Instruct: <instrucao>\nQuery:<pergunta>"``, ou a pergunta sem
            alteracao se a instrucao estiver vazia. Os documentos sao
            vetorizados sem instrucao, como recomenda o modelo.
        """
        instrucao = self.config.instrucao_consulta.strip()
        return f"Instruct: {instrucao}\nQuery:{pergunta}" if instrucao else pergunta


def _para_saida(posicao: int, c: _Candidato) -> ChunkRanqueado:
    """Converta o estado interno no formato entregue ao agente.

    Parameters
    ----------
    posicao : int
        Posicao final, comecando em 1.
    c : _Candidato
        Candidato com as pontuacoes acumuladas.

    Returns
    -------
    ChunkRanqueado
        Chunk com todas as pontuacoes.
    """
    return ChunkRanqueado(
        posicao=posicao,
        id=c.chunk.id,
        documento_id=c.chunk.documento_id,
        documento_nome=c.chunk.documento_nome,
        indice=c.chunk.indice,
        texto=c.chunk.texto,
        n_tokens=c.chunk.n_tokens,
        score_vetorial=c.score_vetorial,
        score_bm25=c.score_bm25,
        score_rrf=c.score_rrf,
        score_rerank_rapido=c.score_rapido,
        score_rerank_denso=c.score_denso,
    )
