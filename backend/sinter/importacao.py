"""Leitura do CSV do cadastro imobiliario (uma linha por unidade).

Todos os valores sao lidos como texto: ``inscricao_imobiliaria`` e
``geolot`` preservam pontos e zeros a esquerda. Cada linha recebe um
identificador: a propria inscricao, ou ``linha-N`` quando a inscricao
esta vazia ou repete uma linha anterior (a repeticao vira pendencia).
"""

from __future__ import annotations

import csv
import io
import re
import unicodedata
from dataclasses import dataclass

COLUNAS_OBRIGATORIAS = ("geolot", "inscricao_imobiliaria")
COLUNAS_TIPO = ("tipo_cadastro", "tipo_imovel")
"""Pelo menos uma: tipo municipal (com de-para) ou ``tipoImovel`` do Sinter."""
ALIASES = {"tp_arquitetonico": "tipo_arquitetonico"}
"""Nomes do leiaute do Sinter que nao viram o nome interno so com snake_case."""
COLUNAS_RESERVADAS = frozenset(
    {"chave", "importacao_id", "id_imovel", "linha", "colunas", "status", "inscricao_duplicada"}
)
"""Nomes usados pelo grafo no no ``:Imovel``; nao podem vir do CSV."""
MAX_LINHAS = 50_000


class ErroCadastro(ValueError):
    """O CSV nao pode ser importado (ilegivel, sem colunas obrigatorias, grande demais)."""


@dataclass(frozen=True)
class LinhaCadastro:
    """Uma unidade lida do CSV.

    Attributes
    ----------
    linha : int
        Numero da linha no arquivo (o cabecalho e a linha 1).
    identificador : str
        Inscricao, ou ``linha-N`` se ela estiver vazia ou repetida.
    campos : dict of str to str
        Valores da linha, como texto e sem espacos nas pontas.
    duplicada : bool
        ``True`` se a inscricao ja apareceu em uma linha anterior.
    """

    linha: int
    identificador: str
    campos: dict[str, str]
    duplicada: bool = False


def ler_cadastro(
    dados: bytes,
    obrigatorias: tuple[str, ...] = COLUNAS_OBRIGATORIAS,
    exigir_tipo: bool = True,
) -> tuple[list[str], list[LinhaCadastro], list[str]]:
    """Le o CSV do cadastro.

    Aceita separador ``,`` ou ``;`` e codificacao UTF-8 (com ou sem BOM);
    se o arquivo nao for UTF-8, le como Latin-1 e avisa. Os nomes das
    colunas sao normalizados por :func:`normalizar_coluna`, entao o
    leiaute municipal (``inscricao_imobiliaria``) e o do Sinter
    (``inscricaoImobiliaria``) sao aceitos.

    Parameters
    ----------
    dados : bytes
        Conteudo do arquivo.
    obrigatorias : tuple of str, optional
        Colunas que precisam existir (ja normalizadas).
    exigir_tipo : bool, optional
        Exige uma das colunas de ``COLUNAS_TIPO``.

    Returns
    -------
    tuple
        ``(colunas, linhas, avisos)``.

    Raises
    ------
    ErroCadastro
        Se o arquivo estiver vazio, sem alguma coluna obrigatoria, com
        coluna reservada ou com mais de ``MAX_LINHAS`` linhas.
    """
    avisos: list[str] = []
    try:
        texto = dados.decode("utf-8-sig")
    except UnicodeDecodeError:
        texto = dados.decode("latin-1")
        avisos.append("O CSV nao esta em UTF-8; lido como Latin-1. Confira os acentos.")
    if not texto.strip():
        raise ErroCadastro("O CSV esta vazio")

    leitor = csv.reader(io.StringIO(texto, newline=""), delimiter=_separador(texto))
    try:
        cabecalho = next(leitor)
    except StopIteration as erro:
        raise ErroCadastro("O CSV esta vazio") from erro
    colunas = [normalizar_coluna(c) for c in cabecalho]
    if len(set(colunas)) != len(colunas) or "" in colunas:
        raise ErroCadastro("O cabecalho do CSV tem coluna vazia ou repetida")
    faltando = [c for c in obrigatorias if c not in colunas]
    if exigir_tipo and not any(c in colunas for c in COLUNAS_TIPO):
        faltando.append(" ou ".join(COLUNAS_TIPO))
    if faltando:
        encontradas = ", ".join(colunas)
        raise ErroCadastro(
            f"Colunas obrigatorias ausentes no CSV: {', '.join(faltando)}. "
            f"Colunas encontradas: {encontradas}"
        )
    reservadas = sorted(set(colunas) & COLUNAS_RESERVADAS)
    if reservadas:
        raise ErroCadastro(f"Colunas com nome reservado no CSV: {', '.join(reservadas)}")

    linhas: list[LinhaCadastro] = []
    vistas: set[str] = set()
    for numero, valores in enumerate(leitor, start=2):
        if not any(v.strip() for v in valores):
            continue
        if len(linhas) >= MAX_LINHAS:
            raise ErroCadastro(f"O CSV passa de {MAX_LINHAS} linhas")
        if len(valores) != len(colunas):
            avisos.append(f"Linha {numero}: {len(valores)} valores para {len(colunas)} colunas")
        campos = {
            c: (valores[i].strip() if i < len(valores) else "") for i, c in enumerate(colunas)
        }
        inscricao = campos.get("inscricao_imobiliaria", "")
        duplicada = bool(inscricao) and inscricao in vistas
        if inscricao and not duplicada:
            identificador = inscricao
            vistas.add(inscricao)
        else:
            identificador = f"linha-{numero}"
        linhas.append(LinhaCadastro(numero, identificador, campos, duplicada))
    if not linhas:
        raise ErroCadastro("O CSV nao tem linhas de dados")
    return colunas, linhas, avisos


def normalizar_coluna(nome: str) -> str:
    """Converta o nome de uma coluna para o padrao interno (snake_case sem acento).

    ``inscricaoImobiliaria``, ``Inscrição Imobiliária`` e
    ``inscricao_imobiliaria`` viram ``inscricao_imobiliaria``;
    ``tpArquitetonico`` vira ``tipo_arquitetonico``.

    Parameters
    ----------
    nome : str
        Nome original do cabecalho.

    Returns
    -------
    str
        Nome normalizado.
    """
    sem_acento = "".join(
        c for c in unicodedata.normalize("NFKD", nome.strip()) if not unicodedata.combining(c)
    )
    snake = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", sem_acento)
    snake = re.sub(r"[^0-9a-zA-Z]+", "_", snake).strip("_").lower()
    return ALIASES.get(snake, snake)


def _separador(texto: str) -> str:
    """Escolhe ``;`` quando o cabecalho tem mais ``;`` que ``,``.

    Parameters
    ----------
    texto : str
        Conteudo do CSV.

    Returns
    -------
    str
        Separador.
    """
    primeira = texto.splitlines()[0] if texto else ""
    return ";" if primeira.count(";") > primeira.count(",") else ","
