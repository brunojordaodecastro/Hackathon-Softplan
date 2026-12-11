"""API HTTP do projeto, no contrato esperado por ``frontend/src/api.js``.

Rotas:

* ``GET    /api/health``: estado do Neo4j, do embedding, dos rerankers e do Ollama.
* ``GET    /api/models``: modelos de chat do Ollama, ``[{"name": ...}]``.
* ``POST   /api/chat``: ``{model, message, session_id}`` ->
  ``{answer, context: [{source, text, score}], model, warnings, timings, retrieved}``.
* ``GET    /api/documents``: ``[{id, name, size, uploaded_at, chunks}]``.
* ``POST   /api/documents``: envio ``multipart`` no campo ``file``; ingere no Neo4j.
* ``DELETE /api/documents/{id}``: remove do Neo4j e da pasta ``documentos/``.
* Rotas do pre-validador Sinter (botao Mapa): ``/api/importacoes...`` e
  ``/api/assistente...``, em :mod:`backend.api.rotas_sinter`.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import FastAPI, File, HTTPException, Request, Response, UploadFile
from pydantic import BaseModel, Field

from backend.api.rotas_sinter import router as rotas_sinter
from backend.busca.config import ConfigBusca
from backend.busca.fabrica import criar_servico_busca
from backend.chatbot.agente import AgenteChat
from backend.chatbot.config import ConfigChat
from backend.chatbot.fabrica import criar_agente
from backend.chatbot.ollama import ClienteOllama, ErroChat
from backend.ingestao.config import ConfigIngestao
from backend.ingestao.documentos import (
    ArquivoGrande,
    ArquivoInvalido,
    ConfigDocumentos,
    DocumentoNaoEncontrado,
    DocumentoResumo,
    ErroDocumento,
    GerenciadorDocumentos,
    LimiteDocumentos,
    ServicoIndisponivel,
)
from backend.ingestao.embeddings import ClienteEmbedding
from backend.ingestao.pipeline import PipelineIngestao
from backend.ingestao.tokenizador import TokenizadorLlama
from backend.sinter.assistente import AssistenteSinter
from backend.sinter.regras import ConjuntoRegras
from backend.sinter.repositorio import RepositorioSinter
from backend.sinter.servico import ServicoSinter
from dados.conexao import ConfigNeo4j, criar_driver, verificar_conexao
from dados.esquema import criar_esquema
from dados.repositorio import RepositorioDocumentos

log = logging.getLogger(__name__)

_STATUS_ERRO_DOCUMENTO: dict[type[ErroDocumento], int] = {
    ArquivoInvalido: 422,
    ArquivoGrande: 413,
    LimiteDocumentos: 409,
    DocumentoNaoEncontrado: 404,
    ServicoIndisponivel: 503,
}


class PedidoChat(BaseModel):
    """Corpo de ``POST /api/chat``."""

    message: str = Field(min_length=1, max_length=4000)
    model: str | None = Field(default=None, max_length=200)
    session_id: str | None = Field(default=None, max_length=100)


class ItemContexto(BaseModel):
    """Trecho de documento usado na resposta."""

    source: str
    text: str
    score: float | None = None


class RespostaChatApi(BaseModel):
    """Corpo da resposta de ``POST /api/chat``."""

    answer: str
    context: list[ItemContexto]
    model: str
    warnings: list[str]
    timings: dict[str, float]
    retrieved: int


class ModeloApi(BaseModel):
    """Item de ``GET /api/models``."""

    name: str


class DocumentoApi(BaseModel):
    """Item de ``GET /api/documents`` e corpo da resposta de ``POST /api/documents``."""

    id: str
    name: str
    size: int | None
    uploaded_at: str | None
    chunks: int


def modelos_de_chat(ollama: ClienteOllama, padrao: str) -> list[str]:
    """Lista os modelos de chat disponiveis, com o padrao em primeiro.

    Modelos de embedding e rerank ficam de fora. Se o Ollama nao
    responder, devolve so o padrao.

    Parameters
    ----------
    ollama : ClienteOllama
        Cliente do Ollama.
    padrao : str
        Modelo configurado em ``CHAT_MODEL``.

    Returns
    -------
    list of str
        Nomes dos modelos, sem repeticao, comecando por ``padrao``.
    """
    try:
        nomes = ollama.modelos()
    except ErroChat:
        return [padrao]
    chat = [n for n in nomes if "embed" not in n.lower() and "rerank" not in n.lower()]
    return [padrao, *[n for n in chat if n != padrao]]


def para_documento_api(documento: DocumentoResumo) -> DocumentoApi:
    """Converta o resumo do gerenciador no formato do frontend.

    Parameters
    ----------
    documento : DocumentoResumo
        Documento do gerenciador.

    Returns
    -------
    DocumentoApi
        ``{id, name, size, uploaded_at, chunks}``.
    """
    return DocumentoApi(
        id=documento.id,
        name=documento.nome,
        size=documento.tamanho_bytes,
        uploaded_at=documento.ingerido_em,
        chunks=documento.n_chunks,
    )


def create_app(
    agente: AgenteChat | None = None,
    ollama: ClienteOllama | None = None,
    config_chat: ConfigChat | None = None,
    documentos: GerenciadorDocumentos | None = None,
    servico_sinter: ServicoSinter | None = None,
    assistente_sinter: AssistenteSinter | None = None,
) -> FastAPI:
    """Cria a aplicacao FastAPI.

    Sem argumentos, a aplicacao monta tudo a partir do ``.env`` ao iniciar
    (driver do Neo4j, busca, Ollama, ingestao) e fecha o driver ao
    encerrar. Os argumentos servem para os testes injetarem dependencias
    falsas.

    Parameters
    ----------
    agente : AgenteChat or None, optional
        Agente ja montado. ``None`` monta o agente real.
    ollama : ClienteOllama or None, optional
        Cliente usado para listar modelos. Obrigatorio se ``agente`` for
        informado.
    config_chat : ConfigChat or None, optional
        Configuracao do chat. ``None`` usa :meth:`ConfigChat.do_ambiente`.
    documentos : GerenciadorDocumentos or None, optional
        Gerenciador de documentos injetado. So e usado junto com
        ``agente``; sem ele, as rotas de documentos respondem 503.
    servico_sinter : ServicoSinter or None, optional
        Servico do pre-validador injetado (testes). Sozinho ou junto com
        ``agente``, faz a aplicacao nao montar nada real.
    assistente_sinter : AssistenteSinter or None, optional
        Assistente do pre-validador injetado (testes).

    Returns
    -------
    fastapi.FastAPI
        Aplicacao pronta para o ``uvicorn``.

    Raises
    ------
    ValueError
        Se ``agente`` for informado sem ``ollama``.
    """
    if agente is not None and ollama is None:
        raise ValueError("Informe ollama junto com agente")
    injetado = agente is not None or servico_sinter is not None

    @asynccontextmanager
    async def ciclo_de_vida(app: FastAPI) -> AsyncIterator[None]:
        """Prepara as dependencias da aplicacao e as libera ao encerrar.

        Parameters
        ----------
        app : fastapi.FastAPI
            Aplicacao; as dependencias ficam em ``app.state``.

        Returns
        -------
        AsyncIterator of None
            Gerador do ``lifespan``: o codigo antes do ``yield`` roda ao
            iniciar e o ``finally`` fecha o driver do Neo4j ao encerrar.
        """
        if injetado:
            app.state.agente = agente
            app.state.ollama = ollama
            app.state.config_chat = config_chat or (agente.config if agente else ConfigChat())
            app.state.documentos = documentos
            app.state.verificar_neo4j = None
            app.state.sinter = servico_sinter
            app.state.assistente_sinter = assistente_sinter
            yield
            return
        cfg_chat = config_chat or ConfigChat.do_ambiente()
        cfg_busca = ConfigBusca.do_ambiente()
        cfg_ingestao = ConfigIngestao.do_ambiente()
        cfg_neo4j = ConfigNeo4j.do_ambiente()
        driver = criar_driver(cfg_neo4j)
        try:
            log.info("Neo4j: %s", verificar_conexao(driver))
            criar_esquema(driver, cfg_busca.embedding_dim, database=cfg_neo4j.database)
        except Exception as erro:  # noqa: BLE001 - a API sobe e o /health mostra o problema
            log.warning("Neo4j indisponivel ao iniciar: %s", erro)
        app.state.agente, app.state.ollama = criar_agente(
            driver, cfg_busca, cfg_chat, database=cfg_neo4j.database
        )
        app.state.config_chat = cfg_chat
        app.state.documentos = _criar_gerenciador(driver, cfg_ingestao, cfg_neo4j.database)
        app.state.verificar_neo4j = _verificador_neo4j(driver)
        app.state.sinter, app.state.assistente_sinter = _montar_sinter(
            driver, cfg_neo4j.database, app.state.ollama, cfg_chat, cfg_busca
        )
        try:
            yield
        finally:
            driver.close()

    app = FastAPI(title="RAG chatbot e pre-validador Sinter", lifespan=ciclo_de_vida)
    app.include_router(rotas_sinter)

    @app.get("/api/health")
    def saude(request: Request) -> dict:
        """Informa o estado de cada servico usado pelo chatbot.

        Parameters
        ----------
        request : fastapi.Request
            Requisicao atual (da acesso ao ``app.state``).

        Returns
        -------
        dict
            ``{"ok": bool, "servicos": {nome: bool}}``; ``ok`` e ``True`` so se
            todos os servicos responderem.
        """
        status = request.app.state.agente.status_servicos()
        if request.app.state.verificar_neo4j is not None:
            status["neo4j"] = request.app.state.verificar_neo4j()
        return {"ok": all(status.values()), "servicos": status}

    @app.get("/api/models")
    def modelos(request: Request) -> list[ModeloApi]:
        """Lista os modelos de chat do Ollama, com o padrao em primeiro.

        Parameters
        ----------
        request : fastapi.Request
            Requisicao atual.

        Returns
        -------
        list of ModeloApi
            ``[{"name": ...}]``; so o padrao se o Ollama nao responder.
        """
        padrao = request.app.state.config_chat.modelo
        return [ModeloApi(name=n) for n in modelos_de_chat(request.app.state.ollama, padrao)]

    @app.post("/api/chat")
    def conversar(pedido: PedidoChat, request: Request) -> RespostaChatApi:
        """Responde a mensagem do usuario com base nos documentos.

        Parameters
        ----------
        pedido : PedidoChat
            ``{message, model, session_id}``. Modelo desconhecido vira o
            padrao; sem ``session_id``, o pedido nao tem historico.
        request : fastapi.Request
            Requisicao atual.

        Returns
        -------
        RespostaChatApi
            Resposta em portugues, trechos usados (``context``), modelo,
            avisos, tempos e quantidade de chunks recuperados.

        Raises
        ------
        fastapi.HTTPException
            422 se a mensagem for vazia; 503 se o Ollama falhar.
        """
        if not pedido.message.strip():
            raise HTTPException(status_code=422, detail="A mensagem esta vazia.")
        estado = request.app.state
        padrao = estado.config_chat.modelo
        modelo = padrao
        if (
            pedido.model
            and pedido.model != padrao
            and pedido.model in modelos_de_chat(estado.ollama, padrao)
        ):
            modelo = pedido.model
        sessao = pedido.session_id or f"anonima-{uuid.uuid4()}"
        try:
            r = estado.agente.responder(pedido.message, sessao=sessao, modelo=modelo)
        except ErroChat as erro:
            raise HTTPException(
                status_code=503, detail=f"Modelo de chat indisponivel: {erro}"
            ) from erro
        return RespostaChatApi(
            answer=r.resposta,
            context=[ItemContexto(source=t.fonte, text=t.texto, score=t.score) for t in r.contexto],
            model=r.modelo,
            warnings=r.avisos,
            timings={k: round(v, 3) for k, v in r.tempos_s.items()},
            retrieved=r.n_recuperados,
        )

    @app.get("/api/documents")
    def listar_documentos(request: Request) -> list[DocumentoApi]:
        """Lista os documentos ingeridos no Neo4j.

        Parameters
        ----------
        request : fastapi.Request
            Requisicao atual.

        Returns
        -------
        list of DocumentoApi
            ``[{id, name, size, uploaded_at, chunks}]``, do mais recente ao
            mais antigo.

        Raises
        ------
        fastapi.HTTPException
            503 se o Neo4j ou a gestao de documentos estiverem indisponiveis.
        """
        gerenciador = _gerenciador(request)
        try:
            return [para_documento_api(d) for d in gerenciador.listar()]
        except Exception as erro:
            raise HTTPException(status_code=503, detail=f"Neo4j indisponivel: {erro}") from erro

    @app.post("/api/documents", status_code=201)
    def enviar_documento(
        request: Request, response: Response, file: Annotated[UploadFile, File()]
    ) -> DocumentoApi:
        """Recebe um arquivo (PDF, DOCX, CSV, TXT ou MD) e faz a ingestao.

        Parameters
        ----------
        request : fastapi.Request
            Requisicao atual.
        response : fastapi.Response
            Resposta, para trocar o status para 200 quando o conteudo ja
            existia.
        file : fastapi.UploadFile
            Arquivo enviado no campo ``file`` do formulario ``multipart``.

        Returns
        -------
        DocumentoApi
            Documento gravado: status 201 se novo, 200 se o mesmo conteudo
            ja estava no banco.

        Raises
        ------
        fastapi.HTTPException
            422 (formato, vazio, corrompido ou sem texto), 413 (grande
            demais), 409 (limite de documentos) ou 503 (servico fora do ar).
        """
        gerenciador = _gerenciador(request)
        conteudo = file.file.read(gerenciador.max_bytes + 1)
        try:
            resultado = gerenciador.enviar(file.filename or "", conteudo)
        except ErroDocumento as erro:
            raise _http_de(erro) from erro
        if not resultado.novo:
            response.status_code = 200
        return para_documento_api(resultado.documento)

    @app.delete("/api/documents/{documento_id}", status_code=204)
    def remover_documento(documento_id: str, request: Request) -> Response:
        """Remove o documento do Neo4j e o arquivo da pasta ``documentos/``.

        Parameters
        ----------
        documento_id : str
            ``id`` do documento (SHA-256 do conteudo).
        request : fastapi.Request
            Requisicao atual.

        Returns
        -------
        fastapi.Response
            Resposta vazia com status 204.

        Raises
        ------
        fastapi.HTTPException
            404 se o documento nao existir.
        """
        try:
            _gerenciador(request).remover(documento_id)
        except ErroDocumento as erro:
            raise _http_de(erro) from erro
        return Response(status_code=204)

    return app


def _gerenciador(request: Request) -> GerenciadorDocumentos:
    """Devolve o gerenciador de documentos da aplicacao.

    Parameters
    ----------
    request : fastapi.Request
        Requisicao atual.

    Returns
    -------
    GerenciadorDocumentos
        Gerenciador configurado no ciclo de vida.

    Raises
    ------
    fastapi.HTTPException
        503 se a aplicacao foi criada sem gerenciador.
    """
    gerenciador = getattr(request.app.state, "documentos", None)
    if gerenciador is None:
        raise HTTPException(status_code=503, detail="Gestao de documentos indisponivel.")
    return gerenciador


def _http_de(erro: ErroDocumento) -> HTTPException:
    """Converta um erro da gestao de documentos na resposta HTTP correspondente.

    Parameters
    ----------
    erro : ErroDocumento
        Erro do gerenciador.

    Returns
    -------
    fastapi.HTTPException
        422 (arquivo invalido), 413 (grande demais), 409 (limite), 404 (nao
        encontrado) ou 503 (servico fora do ar).
    """
    codigo = next((c for tipo, c in _STATUS_ERRO_DOCUMENTO.items() if isinstance(erro, tipo)), 500)
    return HTTPException(status_code=codigo, detail=str(erro))


def _criar_gerenciador(
    driver: object, config: ConfigIngestao, database: str | None
) -> GerenciadorDocumentos:
    """Monta o gerenciador de documentos com o pipeline de ingestao real.

    Parameters
    ----------
    driver : neo4j.Driver
        Driver do Neo4j.
    config : ConfigIngestao
        URL do embedding, dimensao e tamanho dos chunks.
    database : str or None
        Banco do Neo4j.

    Returns
    -------
    GerenciadorDocumentos
        Gerenciador ligado ao Neo4j e ao llama.cpp.
    """
    repositorio = RepositorioDocumentos(driver, database=database)
    pipeline = PipelineIngestao(
        TokenizadorLlama(config.embedding_url, timeout_s=config.timeout_s),
        ClienteEmbedding(
            config.embedding_url,
            config.embedding_dim,
            config.lote_embedding,
            timeout_s=config.timeout_s,
        ),
        repositorio,
        config.tokens_por_chunk,
    )
    return GerenciadorDocumentos(pipeline, repositorio, ConfigDocumentos.do_ambiente())


def _montar_sinter(
    driver: object,
    database: str | None,
    ollama: ClienteOllama,
    config_chat: ConfigChat,
    config_busca: ConfigBusca,
) -> tuple[ServicoSinter, AssistenteSinter]:
    """Monta o pre-validador sobre o mesmo driver do RAG, com rotulos proprios.

    Parameters
    ----------
    driver : neo4j.Driver
        Driver da aplicacao.
    database : str or None
        Banco do Neo4j.
    ollama : ClienteOllama
        Modelo local usado pelo assistente.
    config_chat : ConfigChat
        Limites do modelo.
    config_busca : ConfigBusca
        Busca no banco de vetores (documentos do botao Documentos).

    Returns
    -------
    tuple (ServicoSinter, AssistenteSinter)
        Servico e assistente prontos.
    """
    repositorio = RepositorioSinter(driver, database=database)
    try:
        repositorio.criar_esquema()
    except Exception as erro:  # noqa: BLE001 - a API sobe e as rotas mostram o problema
        log.warning("Esquema do pre-validador nao criado: %s", erro)
    servico = ServicoSinter(repositorio, ConjuntoRegras.carregar())
    busca = criar_servico_busca(driver, config_busca, database=database)
    return servico, AssistenteSinter(servico, ollama, config_chat, busca=busca)


def _verificador_neo4j(driver: object) -> Callable[[], bool]:
    """Cria a funcao que testa a conexao com o Neo4j no ``/api/health``.

    Parameters
    ----------
    driver : neo4j.Driver
        Driver da aplicacao.

    Returns
    -------
    callable
        Funcao sem argumentos que devolve ``True`` se o Neo4j responder.
    """

    def verificar() -> bool:
        """Testa a conexao com o Neo4j.

        Returns
        -------
        bool
            ``True`` se o servidor responder.
        """
        try:
            driver.verify_connectivity()
            return True
        except Exception:  # noqa: BLE001
            return False

    return verificar
