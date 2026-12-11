"""Divisao de texto em chunks de tamanho fixo em tokens."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class Trecho:
    """Chunk de texto antes da vetorizacao.

    Attributes
    ----------
    indice : int
        Posicao do trecho no documento, comecando em 0 e sem lacunas.
    texto : str
        Texto do trecho, exatamente como esta no documento.
    n_tokens : int
        Quantidade de tokens do trecho.
    inicio_byte : int
        Offset, em bytes UTF-8, do inicio do trecho no documento.
    fim_byte : int
        Offset, em bytes UTF-8, do fim (exclusivo) do trecho no documento.
    """

    indice: int
    texto: str
    n_tokens: int
    inicio_byte: int
    fim_byte: int


def dividir_em_chunks(
    texto: str,
    comprimentos_tokens: Sequence[int],
    tokens_por_chunk: int = 1024,
) -> list[Trecho]:
    """Divide o texto em chunks estaticos de ``tokens_por_chunk`` tokens.

    Os chunks sao consecutivos e sem sobreposicao. Todos tem exatamente
    ``tokens_por_chunk`` tokens, exceto o ultimo, que fica com o resto.
    Quando um corte cairia no meio de um caractere UTF-8 (um emoji pode
    ocupar varios tokens), o corte recua ate o inicio do caractere; esse
    chunk fica com ate 3 tokens a menos. So quando um unico caractere tem
    mais tokens que ``tokens_por_chunk`` o corte avanca e o chunk passa do
    limite. Chunks so com espacos em branco sao descartados e os indices
    sao renumerados.

    Parameters
    ----------
    texto : str
        Texto completo do documento.
    comprimentos_tokens : Sequence of int
        Comprimento, em bytes UTF-8, de cada token do texto, na ordem.
        E o retorno de :meth:`TokenizadorLlama.comprimentos_em_bytes`.
    tokens_por_chunk : int, optional
        Tamanho de cada chunk, em tokens. O padrao e 1024.

    Returns
    -------
    list of Trecho
        Chunks em ordem. Concatenar ``texto`` de todos os trechos (antes do
        descarte dos vazios) reconstroi o texto original. Lista vazia se o
        texto for vazio.

    Raises
    ------
    ValueError
        Se ``tokens_por_chunk`` for menor que 1, se algum comprimento for
        menor que 1 ou se a soma dos comprimentos nao for o tamanho do
        texto em bytes.
    """
    if tokens_por_chunk < 1:
        raise ValueError(f"tokens_por_chunk deve ser >= 1, recebido {tokens_por_chunk}")
    dados = texto.encode("utf-8")
    if any(c < 1 for c in comprimentos_tokens):
        raise ValueError("Todo token deve ter pelo menos 1 byte")
    if sum(comprimentos_tokens) != len(dados):
        raise ValueError(
            f"Os tokens somam {sum(comprimentos_tokens)} bytes, mas o texto tem {len(dados)}"
        )

    fins = _somas_acumuladas(comprimentos_tokens)
    n = len(fins)
    trechos: list[Trecho] = []
    i = 0
    while i < n:
        j = _ajustar_corte(dados, fins, i, min(i + tokens_por_chunk, n))
        inicio = fins[i - 1] if i > 0 else 0
        fim = fins[j - 1]
        parte = dados[inicio:fim].decode("utf-8")
        if parte.strip():
            trechos.append(Trecho(len(trechos), parte, j - i, inicio, fim))
        i = j
    return trechos


def _somas_acumuladas(valores: Sequence[int]) -> list[int]:
    """Calcula a soma acumulada de uma sequencia.

    Parameters
    ----------
    valores : Sequence of int
        Valores a acumular.

    Returns
    -------
    list of int
        ``resultado[k]`` e a soma de ``valores[0..k]``; para comprimentos de
        tokens, e o offset do fim do token ``k``.
    """
    total, saida = 0, []
    for v in valores:
        total += v
        saida.append(total)
    return saida


def _ajustar_corte(dados: bytes, fins: list[int], i: int, j: int) -> int:
    """Move o corte para nao separar os bytes de um caractere UTF-8.

    Parameters
    ----------
    dados : bytes
        Texto completo em UTF-8.
    fins : list of int
        Offset do fim de cada token.
    i : int
        Indice do primeiro token do chunk.
    j : int
        Indice (exclusivo) do ultimo token candidato.

    Returns
    -------
    int
        Novo indice exclusivo do fim do chunk, sempre maior que ``i``.
        Recua enquanto o corte cair em um byte de continuacao; se recuar
        esvaziaria o chunk, avanca ate o fim do caractere.
    """
    n = len(fins)
    k = j
    while i < k < n and _e_continuacao(dados[fins[k - 1]]):
        k -= 1
    if k > i:
        return k
    k = j
    while k < n and _e_continuacao(dados[fins[k - 1]]):
        k += 1
    return k


def _e_continuacao(byte: int) -> bool:
    """Indica se um byte e de continuacao em UTF-8 (formato ``10xxxxxx``).

    Parameters
    ----------
    byte : int
        Valor do byte, de 0 a 255.

    Returns
    -------
    bool
        ``True`` se o byte nao puder iniciar um caractere.
    """
    return byte & 0xC0 == 0x80
