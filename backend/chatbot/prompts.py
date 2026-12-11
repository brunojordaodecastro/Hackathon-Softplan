"""Prompt do chatbot: instrucoes em portugues e montagem do contexto RAG."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from backend.busca.servico import ChunkRanqueado
from backend.chatbot.config import ConfigChat

SISTEMA = (
    "Você é o assistente de documentos deste projeto. Siga estas regras:\n"
    "1. Responda SEMPRE em português do Brasil, mesmo que a pergunta ou os trechos estejam "
    "em outro idioma. Nunca responda em espanhol nem em inglês.\n"
    "2. Use apenas as informações dos trechos de documentos fornecidos. Se a resposta não "
    "estiver nos trechos, diga que não encontrou essa informação nos documentos.\n"
    "3. Quando usar um trecho, cite o número dele entre colchetes, por exemplo [1].\n"
    "4. Seja claro e direto. Para cumprimentos ou conversa simples, responda de forma breve "
    "e cordial."
)
"""Mensagem de sistema enviada em toda conversa."""

LEMBRETE = "Responda em português do Brasil."
REFORCO = (
    "IMPORTANTE: escreva a resposta inteira somente em português do Brasil. "
    "Não use espanhol nem inglês."
)
SEM_TRECHOS = "Nenhum trecho relevante foi encontrado nos documentos."
_MOLDE = "Trechos dos documentos:\n{contexto}\n\nPergunta: {pergunta}\n\n{final}"
MARGEM_TOKENS = 256
"""Folga, em tokens, para o template de chat do modelo e erros da estimativa."""
MIN_CHARS_TRECHO = 200
"""Menor pedaco de trecho que vale a pena incluir quando o espaco acaba."""


@dataclass(frozen=True)
class TrechoContexto:
    """Trecho de documento que entrou no prompt.

    Attributes
    ----------
    numero : int
        Numero do trecho no prompt (o modelo cita como ``[numero]``).
    fonte : str
        Arquivo e posicao do trecho, por exemplo ``"manual.md, trecho 3"``.
    texto : str
        Texto enviado ao modelo (pode estar cortado).
    truncado : bool
        ``True`` se o texto foi cortado para caber no contexto.
    chunk_id : str
        ``id`` do chunk no Neo4j.
    score : float or None
        Nota de relevancia da ultima etapa de rerank que rodou.
    """

    numero: int
    fonte: str
    texto: str = field(repr=False)
    truncado: bool
    chunk_id: str
    score: float | None


def calcular_orcamento_chars(
    config: ConfigChat, pergunta: str, historico: Sequence[tuple[str, str]]
) -> int:
    """Calcula quantos caracteres de trechos cabem no prompt.

    Reserva os tokens da resposta e uma margem, converte o resto em
    caracteres com ``config.chars_por_token`` e desconta o sistema, a
    pergunta, o historico e o molde da mensagem.

    Parameters
    ----------
    config : ConfigChat
        Janela de contexto, limite da resposta e caracteres por token.
    pergunta : str
        Pergunta atual.
    historico : Sequence of tuple (str, str)
        Pares ``(pergunta, resposta)`` que entram no prompt.

    Returns
    -------
    int
        Caracteres disponiveis para os trechos (0 ou mais).
    """
    tokens_livres = config.num_ctx - config.max_tokens_resposta - MARGEM_TOKENS
    chars_livres = int(tokens_livres * config.chars_por_token)
    fixos = len(SISTEMA) + len(pergunta) + len(_MOLDE) + max(len(LEMBRETE), len(REFORCO))
    fixos += sum(len(p) + len(r) + 20 for p, r in historico)
    return max(chars_livres - fixos, 0)


def montar_contexto(
    chunks: Sequence[ChunkRanqueado], orcamento_chars: int
) -> tuple[str, list[TrechoContexto]]:
    r"""Formata os chunks mais relevantes como texto numerado, dentro do orcamento.

    Os chunks entram na ordem recebida (a do rerank). Quando o proximo
    chunk nao cabe inteiro, ele entra cortado se sobrarem pelo menos
    ``MIN_CHARS_TRECHO`` caracteres; depois disso a montagem para. O
    primeiro chunk sempre entra, ainda que cortado.

    Parameters
    ----------
    chunks : Sequence of ChunkRanqueado
        Chunks em ordem de relevancia.
    orcamento_chars : int
        Caracteres disponiveis (ver :func:`calcular_orcamento_chars`).

    Returns
    -------
    tuple (str, list of TrechoContexto)
        Texto do contexto, com blocos ``"[n] Fonte: ...\n<texto>"``
        separados por linha em branco, e a lista dos trechos usados.
        ``("", [])`` se ``chunks`` for vazio.
    """
    blocos: list[str] = []
    trechos: list[TrechoContexto] = []
    restante = orcamento_chars
    for numero, chunk in enumerate(chunks, start=1):
        fonte = f"{chunk.documento_nome or 'documento sem nome'}, trecho {chunk.indice + 1}"
        cabecalho = f"[{numero}] Fonte: {fonte}\n"
        espaco = restante - len(cabecalho) - 2
        if trechos and espaco < MIN_CHARS_TRECHO:
            break
        texto = _cortar(chunk.texto.strip(), max(espaco, MIN_CHARS_TRECHO))
        blocos.append(cabecalho + texto)
        nota = chunk.score_rerank_denso
        if nota is None:
            nota = chunk.score_rerank_rapido
        trechos.append(
            TrechoContexto(numero, fonte, texto, texto != chunk.texto.strip(), chunk.id, nota)
        )
        restante -= len(cabecalho) + len(texto) + 2
        if texto != chunk.texto.strip():
            break
    return "\n\n".join(blocos), trechos


def montar_mensagens(
    pergunta: str,
    contexto: str,
    historico: Sequence[tuple[str, str]] = (),
    reforco: bool = False,
) -> list[dict[str, str]]:
    """Monta a lista de mensagens enviada ao modelo de chat.

    Parameters
    ----------
    pergunta : str
        Pergunta atual do usuario.
    contexto : str
        Trechos formatados por :func:`montar_contexto`. Vazio indica que a
        busca nao achou nada.
    historico : Sequence of tuple (str, str), optional
        Pares ``(pergunta, resposta)`` anteriores, do mais antigo ao mais
        recente.
    reforco : bool, optional
        Se ``True``, troca o lembrete final por uma instrucao mais forte de
        idioma (usada ao refazer uma resposta que nao veio em portugues).

    Returns
    -------
    list of dict
        Mensagens ``system``, historico (``user``/``assistant``) e a
        mensagem final do usuario com trechos, pergunta e lembrete.
    """
    mensagens = [{"role": "system", "content": SISTEMA}]
    for anterior, resposta in historico:
        mensagens.append({"role": "user", "content": anterior})
        mensagens.append({"role": "assistant", "content": resposta})
    final = REFORCO if reforco else LEMBRETE
    conteudo = _MOLDE.format(contexto=contexto or SEM_TRECHOS, pergunta=pergunta, final=final)
    mensagens.append({"role": "user", "content": conteudo})
    return mensagens


def _cortar(texto: str, limite: int) -> str:
    """Corta um texto no ultimo espaco antes do limite e marca o corte.

    Parameters
    ----------
    texto : str
        Texto original.
    limite : int
        Tamanho maximo do resultado, incluindo a marca ``" [...]"``.

    Returns
    -------
    str
        O proprio texto se couber; senao, o inicio dele seguido de ``" [...]"``.
    """
    if len(texto) <= limite:
        return texto
    marca = " [...]"
    alvo = max(limite - len(marca), 1)
    corte = texto.rfind(" ", 0, alvo)
    if corte < alvo // 2:
        corte = alvo
    return texto[:corte].rstrip() + marca
