"""Rotas HTTP do pre-validador Sinter (botao Mapa do frontend).

* ``POST  /api/importacoes``: recebe CSV e GeoJSON (e, opcionalmente, o CSV
  de referencia), cruza por geolot e valida.
* ``GET   /api/importacoes/{id}/imoveis``: imoveis, status, pendencias e mapa.
* ``PATCH /api/importacoes/{id}/imoveis/{inscricao}``: registra a correcao
  confirmada e revalida o imovel.
* ``POST  /api/assistente/explicar``: explica uma pendencia do validador.
* ``POST  /api/assistente/perguntar``: pergunta livre, so sobre temas juridicos.
* ``GET   /api/assistente/status``: indica se o modelo local esta no ar.
"""

from __future__ import annotations

from collections.abc import Callable

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from backend.chatbot.ollama import ErroChat
from backend.sinter.assistente import AssistenteSinter
from backend.sinter.modelos import ConflitoCorrecao
from backend.sinter.servico import ArquivoRecebido, ErroSinter, NaoEncontrado, ServicoSinter

LIMITE_ARQUIVO = 20 * 1024 * 1024
"""Tamanho maximo de cada arquivo enviado (20 MB)."""

router = APIRouter(prefix="/api", tags=["sinter"])


class PedidoCorrecao(BaseModel):
    """Corpo de ``PATCH /api/importacoes/{id}/imoveis/{inscricao}``."""

    campo: str = Field(min_length=1, max_length=100)
    valor: str = Field(max_length=300)
    fonte: str = Field(min_length=1, max_length=300)
    observacao: str = Field(default="", max_length=1000)


class PedidoExplicacao(BaseModel):
    """Corpo de ``POST /api/assistente/explicar``."""

    importacao_id: str = Field(min_length=1, max_length=64)
    inscricao: str = Field(min_length=1, max_length=100)
    pendencia_id: str = Field(min_length=1, max_length=40)


class PedidoPergunta(BaseModel):
    """Corpo de ``POST /api/assistente/perguntar``."""

    importacao_id: str = Field(min_length=1, max_length=64)
    inscricao: str | None = Field(default=None, max_length=100)
    pergunta: str = Field(min_length=1, max_length=1000)


@router.post("/importacoes", status_code=201)
async def importar(
    request: Request,
    cadastro: UploadFile = File(...),  # noqa: B008 - padrao do FastAPI
    lotes: UploadFile = File(...),  # noqa: B008
    referencia: UploadFile | None = File(None),  # noqa: B008
) -> dict[str, object]:
    """Importa o cadastro e os lotes, cruza por geolot e valida.

    Parameters
    ----------
    request : fastapi.Request
        Requisicao atual.
    cadastro : fastapi.UploadFile
        ``cadastro_imobiliario.csv`` (uma linha por unidade).
    lotes : fastapi.UploadFile
        ``lotes.geojson`` em EPSG:4326.
    referencia : fastapi.UploadFile or None
        CSV original preservado como evidencia (opcional).

    Returns
    -------
    dict
        ``id`` da importacao, contadores e avisos.

    Raises
    ------
    fastapi.HTTPException
        422 (arquivo ilegivel ou extensao errada), 413 (grande demais) ou
        503 (Neo4j fora do ar).
    """
    servico = _servico(request)
    arquivo_cadastro = await _ler(cadastro, (".csv",), "cadastro")
    arquivo_lotes = await _ler(lotes, (".geojson", ".json"), "lotes")
    arquivo_ref = await _ler(referencia, (".csv",), "referencia") if referencia else None
    return await _executar(servico.importar, arquivo_cadastro, arquivo_lotes, arquivo_ref)


@router.get("/importacoes/{importacao_id}/imoveis")
async def listar_imoveis(importacao_id: str, request: Request) -> dict[str, object]:
    """Devolve imoveis, status, pendencias e referencia ao mapa.

    Parameters
    ----------
    importacao_id : str
        Id devolvido por ``POST /api/importacoes``.
    request : fastapi.Request
        Requisicao atual.

    Returns
    -------
    dict
        ``importacao``, ``contadores``, ``extensao``, ``imoveis`` e ``mapa``.

    Raises
    ------
    fastapi.HTTPException
        404 se a importacao nao existir.
    """
    return await _executar(_servico(request).listar, importacao_id)


@router.patch("/importacoes/{importacao_id}/imoveis/{inscricao}")
async def corrigir(
    importacao_id: str, inscricao: str, pedido: PedidoCorrecao, request: Request
) -> dict[str, object]:
    """Registra a correcao confirmada pelo servidor e revalida o imovel.

    Parameters
    ----------
    importacao_id : str
        Id da importacao.
    inscricao : str
        Identificador do imovel (inscricao, ou ``linha-N``).
    pedido : PedidoCorrecao
        ``{campo, valor, fonte, observacao}``.
    request : fastapi.Request
        Requisicao atual.

    Returns
    -------
    dict
        ``imovel`` revalidado, ``correcao``, ``resolvidas`` e ``novas``.

    Raises
    ------
    fastapi.HTTPException
        404 (imovel), 409 (campo mudou desde a leitura) ou 422 (campo nao
        editavel ou fonte vazia).
    """
    return await _executar(
        _servico(request).corrigir,
        importacao_id,
        inscricao,
        pedido.campo,
        pedido.valor,
        pedido.fonte,
        pedido.observacao,
    )


@router.post("/assistente/explicar")
async def explicar(pedido: PedidoExplicacao, request: Request) -> dict[str, object]:
    """Explica uma pendencia gerada pelo validador ("Como resolver?").

    Parameters
    ----------
    pedido : PedidoExplicacao
        ``{importacao_id, inscricao, pendencia_id}``.
    request : fastapi.Request
        Requisicao atual.

    Returns
    -------
    dict
        Explicacao, proxima acao, fonte, valor sugerido (so com evidencia),
        dado a confirmar, fontes usadas (``context``), modelo e avisos.

    Raises
    ------
    fastapi.HTTPException
        404 se o imovel nao existir ou nao tiver a pendencia.
    """
    r = await _executar(
        _assistente(request).explicar, pedido.importacao_id, pedido.inscricao, pedido.pendencia_id
    )
    return {
        "pendencia": r.pendencia,
        "explicacao": r.explicacao,
        "proxima_acao": r.proxima_acao,
        "fonte": r.fonte,
        "valor_sugerido": r.valor_sugerido,
        "fonte_sugestao": r.fonte_sugestao,
        "dado_a_confirmar": r.dado_a_confirmar,
        "context": [c.para_dict() for c in r.contexto],
        "model": r.modelo,
        "warnings": r.avisos,
    }


@router.post("/assistente/perguntar")
async def perguntar(pedido: PedidoPergunta, request: Request) -> dict[str, object]:
    """Responde uma pergunta juridica sobre o imovel selecionado.

    Parameters
    ----------
    pedido : PedidoPergunta
        ``{importacao_id, inscricao, pergunta}``.
    request : fastapi.Request
        Requisicao atual.

    Returns
    -------
    dict
        ``answer``, ``context`` (fontes), ``model`` e ``warnings``.

    Raises
    ------
    fastapi.HTTPException
        404 (importacao ou imovel), 422 (pergunta invalida) ou 503 (modelo
        fora do ar).
    """
    r = await _executar(
        _assistente(request).perguntar, pedido.importacao_id, pedido.inscricao, pedido.pergunta
    )
    return {
        "answer": r.resposta,
        "context": [c.para_dict() for c in r.contexto],
        "model": r.modelo,
        "warnings": r.avisos,
    }


@router.get("/assistente/status")
async def status_assistente(request: Request) -> dict[str, object]:
    """Informa se o modelo local esta no ar (indicador do painel do assistente).

    Parameters
    ----------
    request : fastapi.Request
        Requisicao atual.

    Returns
    -------
    dict
        ``{"online": bool}``.
    """
    assistente = getattr(request.app.state, "assistente_sinter", None)
    online = bool(assistente) and await run_in_threadpool(assistente.online)
    return {"online": online}


def _servico(request: Request) -> ServicoSinter:
    """Devolve o servico do pre-validador da aplicacao.

    Parameters
    ----------
    request : fastapi.Request
        Requisicao atual.

    Returns
    -------
    ServicoSinter
        Servico montado no ciclo de vida.

    Raises
    ------
    fastapi.HTTPException
        503 se o modulo nao subiu.
    """
    servico = getattr(request.app.state, "sinter", None)
    if servico is None:
        raise HTTPException(503, "Pré-validador indisponível (o Neo4j está no ar?)")
    return servico


def _assistente(request: Request) -> AssistenteSinter:
    """Devolve o assistente do pre-validador da aplicacao.

    Parameters
    ----------
    request : fastapi.Request
        Requisicao atual.

    Returns
    -------
    AssistenteSinter
        Assistente montado no ciclo de vida.

    Raises
    ------
    fastapi.HTTPException
        503 se o assistente nao foi configurado.
    """
    assistente = getattr(request.app.state, "assistente_sinter", None)
    if assistente is None:
        raise HTTPException(503, "Assistente indisponível")
    return assistente


async def _ler(arquivo: UploadFile, extensoes: tuple[str, ...], rotulo: str) -> ArquivoRecebido:
    """Le o upload conferindo extensao e tamanho.

    Parameters
    ----------
    arquivo : fastapi.UploadFile
        Arquivo do formulario.
    extensoes : tuple of str
        Extensoes aceitas.
    rotulo : str
        Nome do campo, para as mensagens de erro.

    Returns
    -------
    ArquivoRecebido
        Nome e conteudo.

    Raises
    ------
    fastapi.HTTPException
        422 (extensao) ou 413 (maior que ``LIMITE_ARQUIVO``).
    """
    nome = arquivo.filename or rotulo
    if not nome.lower().endswith(extensoes):
        raise HTTPException(422, f"Arquivo {rotulo}: envie {' ou '.join(extensoes)}")
    dados = await arquivo.read(LIMITE_ARQUIVO + 1)
    if len(dados) > LIMITE_ARQUIVO:
        raise HTTPException(413, f"Arquivo {rotulo} maior que {LIMITE_ARQUIVO // 2**20} MB")
    return ArquivoRecebido(nome, dados)


async def _executar[T](funcao: Callable[..., T], *args: object) -> T:
    """Roda a funcao fora do event loop (ela acessa Neo4j e Ollama) e traduz os erros.

    Parameters
    ----------
    funcao : callable
        Metodo do servico ou do assistente.
    *args : object
        Argumentos posicionais da funcao.

    Returns
    -------
    T
        O retorno da funcao.

    Raises
    ------
    fastapi.HTTPException
        404, 409, 422 ou 503, conforme o erro do dominio.
    """
    try:
        return await run_in_threadpool(funcao, *args)
    except NaoEncontrado as erro:
        raise HTTPException(404, str(erro)) from erro
    except ConflitoCorrecao as erro:
        raise HTTPException(409, str(erro)) from erro
    except ErroSinter as erro:
        raise HTTPException(422, str(erro)) from erro
    except ErroChat as erro:
        raise HTTPException(503, f"Modelo de chat indisponível: {erro}") from erro
