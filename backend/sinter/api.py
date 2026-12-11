"""Rotas HTTP do pre-validador Sinter.

Todas as rotas ficam sob ``/api``, o prefixo que o Vite encaminha para o
backend em desenvolvimento.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field

from backend.sinter.assistente import (
    ClienteOllama,
    ConfigAssistente,
    ErroAssistente,
    explicar,
    responder,
)
from backend.sinter.importacoes import (
    Alteracao,
    ErroCorrecao,
    Imovel,
    Importacao,
    RepositorioImportacoes,
    criar_importacao,
)
from backend.sinter.leitura import ErroImportacao
from backend.sinter.regras import CAMPOS, Pendencia

LIMITE_ARQUIVO = 20 * 1024 * 1024
"""Tamanho maximo aceito por arquivo enviado, em bytes."""

router = APIRouter(prefix="/api")

_repositorio = RepositorioImportacoes()


def obter_repositorio() -> RepositorioImportacoes:
    """Dependencia com o repositorio de importacoes do processo."""
    return _repositorio


@lru_cache(maxsize=1)
def obter_assistente() -> ClienteOllama:
    """Dependencia com o cliente do Ollama configurado pelo ambiente."""
    return ClienteOllama(ConfigAssistente.do_ambiente())


Repositorio = Annotated[RepositorioImportacoes, Depends(obter_repositorio)]
Assistente = Annotated[ClienteOllama, Depends(obter_assistente)]


class Correcao(BaseModel):
    """Correcao confirmada pelo servidor para um campo do registro."""

    campo: str = Field(max_length=40)
    valor: str | None = Field(default=None, max_length=300)


class PedidoExplicacao(BaseModel):
    """Pedido de explicacao de uma pendencia ja detectada."""

    importacao_id: str
    chave: str
    codigo: str


class Pergunta(BaseModel):
    """Pergunta livre sobre o imovel selecionado."""

    importacao_id: str
    chave: str
    pergunta: str = Field(min_length=1, max_length=500)


@router.post("/importacoes", status_code=201)
async def importar(
    imoveis: Annotated[UploadFile, File(description="imoveis.csv")],
    lotes: Annotated[UploadFile, File(description="lotes.geojson")],
    repositorio: Repositorio,
) -> dict:
    """Recebe ``imoveis.csv`` e ``lotes.geojson`` e executa a validacao inicial.

    Parameters
    ----------
    imoveis : UploadFile
        CSV dos imoveis.
    lotes : UploadFile
        GeoJSON dos lotes.
    repositorio : RepositorioImportacoes
        Onde a importacao fica guardada.

    Returns
    -------
    dict
        ``id``, ``criada_em``, ``arquivos``, ``resumo`` e ``lotes``
        (FeatureCollection so com as geometrias validas).
    """
    nome_imoveis, conteudo_imoveis = await _ler_upload(imoveis, "imoveis.csv")
    nome_lotes, conteudo_lotes = await _ler_upload(lotes, "lotes.geojson")
    try:
        importacao = criar_importacao(nome_imoveis, conteudo_imoveis, nome_lotes, conteudo_lotes)
    except ErroImportacao as erro:
        raise HTTPException(status_code=422, detail=str(erro)) from erro
    repositorio.adicionar(importacao)
    return {
        "id": importacao.id,
        "criada_em": importacao.criada_em.isoformat(),
        "arquivos": {"imoveis": nome_imoveis, "lotes": nome_lotes},
        "resumo": importacao.resumo(),
        "lotes": _lotes_json(importacao),
    }


@router.get("/importacoes/{importacao_id}/imoveis")
def listar_imoveis(importacao_id: str, repositorio: Repositorio) -> dict:
    """Lista os registros da importacao com pendencias e referencia ao mapa.

    Parameters
    ----------
    importacao_id : str
        Identificador da importacao.
    repositorio : RepositorioImportacoes
        Repositorio das importacoes.

    Returns
    -------
    dict
        ``resumo`` e ``imoveis`` na ordem do CSV.
    """
    importacao = _obter_importacao(repositorio, importacao_id)
    return {
        "resumo": importacao.resumo(),
        "imoveis": [_imovel_json(importacao, i) for i in importacao.imoveis.values()],
    }


@router.patch("/importacoes/{importacao_id}/imoveis/{chave}")
def corrigir_imovel(
    importacao_id: str, chave: str, correcao: Correcao, repositorio: Repositorio
) -> dict:
    """Aplica uma correcao confirmada pelo servidor e devolve a revalidacao.

    Parameters
    ----------
    importacao_id : str
        Identificador da importacao.
    chave : str
        Chave do registro (a inscricao imobiliaria).
    correcao : Correcao
        Campo e novo valor; ``valor`` nulo ou vazio esvazia o campo.
    repositorio : RepositorioImportacoes
        Repositorio das importacoes.

    Returns
    -------
    dict
        ``imovel`` revalidado, ``resumo`` atualizado e ``alteracao``.
    """
    try:
        importacao, imovel, alteracao = repositorio.corrigir(
            importacao_id, chave, correcao.campo, correcao.valor
        )
    except KeyError as erro:
        raise HTTPException(
            status_code=404, detail="Importação ou imóvel não encontrado."
        ) from erro
    except ErroCorrecao as erro:
        raise HTTPException(status_code=422, detail=str(erro)) from erro
    return {
        "imovel": _imovel_json(importacao, imovel),
        "resumo": importacao.resumo(),
        "alteracao": _alteracao_json(alteracao),
    }


@router.post("/assistente/explicar")
def explicar_pendencia(
    pedido: PedidoExplicacao, repositorio: Repositorio, assistente: Assistente
) -> dict:
    """Explica, em portugues, uma pendencia ja detectada.

    Parameters
    ----------
    pedido : PedidoExplicacao
        Importacao, registro e codigo da pendencia.
    repositorio : RepositorioImportacoes
        Repositorio das importacoes.
    assistente : ClienteOllama
        Cliente do Ollama.

    Returns
    -------
    dict
        ``chave``, ``codigo``, ``explicacao``, ``acoes``, ``fonte`` e ``modelo``.
    """
    imovel = _obter_imovel(repositorio, pedido.importacao_id, pedido.chave)
    pendencia = next((p for p in imovel.pendencias if p.codigo == pedido.codigo), None)
    if pendencia is None:
        raise HTTPException(status_code=409, detail="Esta pendência não está mais aberta.")
    try:
        resultado = explicar(assistente, dict(imovel.valores), pendencia)
    except ErroAssistente as erro:
        raise HTTPException(status_code=503, detail=str(erro)) from erro
    return {
        "chave": imovel.chave,
        "codigo": pendencia.codigo,
        "explicacao": resultado.explicacao,
        "acoes": resultado.acoes,
        "fonte": pendencia.fonte,
        "modelo": assistente.modelo,
    }


@router.post("/assistente/perguntar")
def perguntar(pedido: Pergunta, repositorio: Repositorio, assistente: Assistente) -> dict:
    """Responde a uma pergunta livre sobre o imovel selecionado.

    Parameters
    ----------
    pedido : Pergunta
        Importacao, registro e pergunta.
    repositorio : RepositorioImportacoes
        Repositorio das importacoes.
    assistente : ClienteOllama
        Cliente do Ollama.

    Returns
    -------
    dict
        ``chave``, ``resposta`` e ``modelo``.
    """
    imovel = _obter_imovel(repositorio, pedido.importacao_id, pedido.chave)
    try:
        resposta = responder(
            assistente, dict(imovel.valores), list(imovel.pendencias), pedido.pergunta.strip()
        )
    except ErroAssistente as erro:
        raise HTTPException(status_code=503, detail=str(erro)) from erro
    return {"chave": imovel.chave, "resposta": resposta, "modelo": assistente.modelo}


@router.get("/assistente/status")
def status_assistente(assistente: Assistente) -> dict:
    """Informa se o Ollama local responde e se o modelo esta instalado.

    Parameters
    ----------
    assistente : ClienteOllama
        Cliente do Ollama.

    Returns
    -------
    dict
        ``disponivel``, ``modelo`` e ``detalhe``.
    """
    return assistente.status()


async def _ler_upload(arquivo: UploadFile, nome_padrao: str) -> tuple[str, bytes]:
    """Le um arquivo enviado respeitando o limite de tamanho."""
    nome = arquivo.filename or nome_padrao
    conteudo = await arquivo.read(LIMITE_ARQUIVO + 1)
    if len(conteudo) > LIMITE_ARQUIVO:
        raise HTTPException(status_code=413, detail=f"{nome} passa do limite de 20 MB.")
    return nome, conteudo


def _obter_importacao(repositorio: RepositorioImportacoes, importacao_id: str) -> Importacao:
    """Busca a importacao ou responde 404."""
    try:
        return repositorio.obter(importacao_id)
    except KeyError as erro:
        raise HTTPException(
            status_code=404, detail="Importação não encontrada. Importe os arquivos de novo."
        ) from erro


def _obter_imovel(repositorio: RepositorioImportacoes, importacao_id: str, chave: str) -> Imovel:
    """Busca o registro na importacao ou responde 404."""
    importacao = _obter_importacao(repositorio, importacao_id)
    imovel = importacao.imoveis.get(chave)
    if imovel is None:
        raise HTTPException(status_code=404, detail="Imóvel não encontrado nesta importação.")
    return imovel


def _pendencia_json(pendencia: Pendencia) -> dict:
    """Serializa uma pendencia com os rotulos de interface do campo."""
    campo = CAMPOS[pendencia.campo]
    return {
        "codigo": pendencia.codigo,
        "tipo": pendencia.tipo,
        "campo": pendencia.campo,
        "rotulo": campo.rotulo,
        "valor_atual": pendencia.valor,
        "resumo": pendencia.resumo,
        "mensagem": pendencia.mensagem,
        "acao": pendencia.acao,
        "evidencia": pendencia.evidencia,
        "fonte": pendencia.fonte,
        "correcao": {
            "tipo": pendencia.correcao,
            "rotulo": campo.rotulo_conferido,
            "placeholder": campo.placeholder,
        },
    }


def _alteracao_json(alteracao: Alteracao) -> dict:
    """Serializa uma correcao confirmada."""
    return {
        "campo": alteracao.campo,
        "rotulo": CAMPOS[alteracao.campo].rotulo,
        "antes": alteracao.antes,
        "depois": alteracao.depois,
        "em": alteracao.em.isoformat(),
    }


def _imovel_json(importacao: Importacao, imovel: Imovel) -> dict:
    """Serializa um registro com status, pendencias, historico e ligacao com o mapa."""
    lote = importacao.lotes.get(imovel.geolot) if imovel.geolot else None
    return {
        "chave": imovel.chave,
        "inscricao": imovel.inscricao,
        "linha": imovel.linha,
        "geolot": imovel.geolot,
        "tem_poligono": lote is not None and lote.valido,
        "status": imovel.status,
        "resumo": imovel.resumo,
        "valores": dict(imovel.valores),
        "pendencias": [_pendencia_json(p) for p in imovel.pendencias],
        "historico": [_alteracao_json(a) for a in imovel.historico],
    }


def _lotes_json(importacao: Importacao) -> dict:
    """Monta a FeatureCollection dos lotes validos, com um ponto interno de cada um."""
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"geolot": geolot, "ponto": list(lote.ponto)},
                "geometry": lote.geometria,
            }
            for geolot, lote in importacao.lotes.items()
            if lote.valido and lote.ponto is not None
        ],
    }
