"""Importacoes em memoria: validacao inicial, correcoes confirmadas e revalidacao.

As importacoes ficam so na memoria do processo. Reiniciar o backend apaga
todas, o que basta para o piloto local.
"""

from __future__ import annotations

import re
import threading
import uuid
from collections import Counter, OrderedDict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal

from backend.sinter.leitura import Lote, ler_imoveis, ler_lotes
from backend.sinter.regras import CAMPOS_EDITAVEIS, Pendencia, validar_imovel

Status = Literal["pendente", "alerta", "ok"]

STATUS_APROVADO = "Passou nas regras testadas"
"""Rotulo do imovel sem pendencia nas regras implementadas."""

_CAMPOS_DECIMAIS = frozenset({"areaTerreno", "areaConstruida"})


class ErroCorrecao(ValueError):
    """Correcao recusada porque o campo nao pode ser editado na revisao."""


@dataclass(frozen=True)
class Alteracao:
    """Correcao confirmada pelo servidor.

    Attributes
    ----------
    campo : str
        Coluna corrigida.
    antes : str or None
        Valor antes da correcao.
    depois : str or None
        Valor gravado (``None`` quando o campo foi esvaziado).
    em : datetime
        Momento da confirmacao, em UTC.
    """

    campo: str
    antes: str | None
    depois: str | None
    em: datetime


@dataclass
class Imovel:
    """Registro importado, identificado pela inscricao dentro da importacao.

    Attributes
    ----------
    chave : str
        Identificador do registro na importacao: a inscricao imobiliaria ou,
        se ela faltar ou se repetir, ``"linha-<n>"``.
    linha : int
        Linha de origem em ``imoveis.csv``.
    valores : dict of str to (str or None)
        Valores atuais, em texto.
    pendencias : list of Pendencia
        Resultado da ultima validacao.
    historico : list of Alteracao
        Correcoes confirmadas, em ordem.
    """

    chave: str
    linha: int
    valores: dict[str, str | None]
    pendencias: list[Pendencia] = field(default_factory=list)
    historico: list[Alteracao] = field(default_factory=list)

    @property
    def inscricao(self) -> str | None:
        """Inscricao imobiliaria do registro."""
        return self.valores.get("inscricaoImobiliaria")

    @property
    def geolot(self) -> str | None:
        """Chave do lote no mapa."""
        return self.valores.get("geolot")

    @property
    def status(self) -> Status:
        """``pendente`` se houver erro cadastral, ``alerta`` se so houver alerta de mapa."""
        if any(p.tipo == "cadastral" for p in self.pendencias):
            return "pendente"
        return "alerta" if self.pendencias else "ok"

    @property
    def resumo(self) -> str:
        """Rotulo curto para a lista: a primeira pendencia ou o status aprovado."""
        if not self.pendencias:
            return STATUS_APROVADO
        extras = len(self.pendencias) - 1
        return self.pendencias[0].resumo + (f" · +{extras}" if extras else "")


@dataclass
class Importacao:
    """Arquivos importados e o estado atual de cada registro.

    Attributes
    ----------
    id : str
        Identificador da importacao.
    criada_em : datetime
        Momento da importacao, em UTC.
    arquivo_imoveis : str
        Nome do CSV recebido.
    arquivo_lotes : str
        Nome do GeoJSON recebido.
    imoveis : dict of str to Imovel
        Registros por chave, na ordem do CSV.
    lotes : dict of str to Lote
        Lotes por ``geolot``.
    """

    id: str
    criada_em: datetime
    arquivo_imoveis: str
    arquivo_lotes: str
    imoveis: dict[str, Imovel]
    lotes: dict[str, Lote]

    def revalidar(self, imovel: Imovel) -> None:
        """Reaplica as regras ao registro e atualiza suas pendencias.

        Parameters
        ----------
        imovel : Imovel
            Registro desta importacao.
        """
        contagem = Counter(i.inscricao for i in self.imoveis.values())
        lote = self.lotes.get(imovel.geolot) if imovel.geolot else None
        repetida = imovel.inscricao is not None and contagem[imovel.inscricao] > 1
        imovel.pendencias = validar_imovel(imovel.valores, lote, inscricao_repetida=repetida)

    def resumo(self) -> dict[str, int]:
        """Contadores da importacao atual.

        Returns
        -------
        dict of str to int
            ``imoveis``, ``poligonos``, ``pendencias_cadastrais``,
            ``alertas_mapa``, ``imoveis_com_pendencia`` e ``aprovados``.
        """
        pendencias = [p for i in self.imoveis.values() for p in i.pendencias]
        com_pendencia = sum(1 for i in self.imoveis.values() if i.pendencias)
        return {
            "imoveis": len(self.imoveis),
            "poligonos": sum(1 for lote in self.lotes.values() if lote.valido),
            "pendencias_cadastrais": sum(1 for p in pendencias if p.tipo == "cadastral"),
            "alertas_mapa": sum(1 for p in pendencias if p.tipo == "mapa"),
            "imoveis_com_pendencia": com_pendencia,
            "aprovados": len(self.imoveis) - com_pendencia,
        }


def criar_importacao(
    arquivo_imoveis: str,
    conteudo_imoveis: bytes,
    arquivo_lotes: str,
    conteudo_lotes: bytes,
) -> Importacao:
    """Le os dois arquivos, liga imoveis e lotes pelo ``geolot`` e valida tudo.

    Parameters
    ----------
    arquivo_imoveis : str
        Nome do CSV, so para exibicao.
    conteudo_imoveis : bytes
        Conteudo de ``imoveis.csv``.
    arquivo_lotes : str
        Nome do GeoJSON, so para exibicao.
    conteudo_lotes : bytes
        Conteudo de ``lotes.geojson``.

    Returns
    -------
    Importacao
        Importacao com todos os registros validados.

    Raises
    ------
    backend.sinter.leitura.ErroImportacao
        Se algum arquivo estiver fora do formato esperado.
    """
    linhas = ler_imoveis(conteudo_imoveis)
    lotes = ler_lotes(conteudo_lotes)
    contagem = Counter(linha.valores["inscricaoImobiliaria"] for linha in linhas)
    imoveis: dict[str, Imovel] = {}
    for linha in linhas:
        inscricao = linha.valores["inscricaoImobiliaria"]
        unica = inscricao is not None and contagem[inscricao] == 1
        chave = inscricao if unica else f"linha-{linha.numero}"
        imoveis[chave] = Imovel(chave=chave, linha=linha.numero, valores=dict(linha.valores))
    importacao = Importacao(
        id=uuid.uuid4().hex,
        criada_em=datetime.now(UTC),
        arquivo_imoveis=arquivo_imoveis,
        arquivo_lotes=arquivo_lotes,
        imoveis=imoveis,
        lotes=lotes,
    )
    for imovel in imoveis.values():
        importacao.revalidar(imovel)
    return importacao


def normalizar_valor(campo: str, valor: str | None) -> str | None:
    """Limpa o valor digitado pelo servidor antes de gravar.

    Remove espacos nas pontas, trata texto vazio como ausente, tira hifen,
    ponto e espacos do CEP, aceita virgula decimal nas areas e passa
    ``temBairro`` para minusculas.

    Parameters
    ----------
    campo : str
        Coluna corrigida.
    valor : str or None
        Valor digitado.

    Returns
    -------
    str or None
        Valor normalizado, ou ``None`` para esvaziar o campo.
    """
    texto = (valor or "").strip()
    if not texto:
        return None
    if campo == "cep":
        return re.sub(r"[\s.\-]", "", texto)
    if campo in _CAMPOS_DECIMAIS and "," in texto and "." not in texto:
        return texto.replace(",", ".")
    if campo == "temBairro":
        return texto.lower()
    return texto


def corrigir(importacao: Importacao, chave: str, campo: str, valor: str | None) -> Alteracao:
    """Aplica uma correcao confirmada, registra antes e depois e revalida.

    Parameters
    ----------
    importacao : Importacao
        Importacao do registro.
    chave : str
        Chave do registro.
    campo : str
        Coluna a corrigir; precisa estar em ``CAMPOS_EDITAVEIS``.
    valor : str or None
        Novo valor; ``None`` ou texto vazio esvaziam o campo.

    Returns
    -------
    Alteracao
        Registro da correcao aplicada.

    Raises
    ------
    KeyError
        Se a chave nao existir na importacao.
    ErroCorrecao
        Se o campo nao puder ser editado na revisao.
    """
    imovel = importacao.imoveis[chave]
    if campo not in CAMPOS_EDITAVEIS:
        raise ErroCorrecao(f"O campo {campo} não pode ser corrigido na revisão.")
    novo = normalizar_valor(campo, valor)
    alteracao = Alteracao(
        campo=campo, antes=imovel.valores.get(campo), depois=novo, em=datetime.now(UTC)
    )
    imovel.valores[campo] = novo
    imovel.historico.append(alteracao)
    importacao.revalidar(imovel)
    return alteracao


class RepositorioImportacoes:
    """Guarda as importacoes em memoria, descartando as mais antigas.

    Parameters
    ----------
    limite : int, optional
        Quantidade maxima de importacoes mantidas.
    """

    def __init__(self, limite: int = 20) -> None:
        self._limite = limite
        self._itens: OrderedDict[str, Importacao] = OrderedDict()
        self._trava = threading.Lock()

    def adicionar(self, importacao: Importacao) -> None:
        """Guarda uma importacao nova.

        Parameters
        ----------
        importacao : Importacao
            Importacao criada por :func:`criar_importacao`.
        """
        with self._trava:
            self._itens[importacao.id] = importacao
            while len(self._itens) > self._limite:
                self._itens.popitem(last=False)

    def obter(self, importacao_id: str) -> Importacao:
        """Busca uma importacao.

        Parameters
        ----------
        importacao_id : str
            Identificador devolvido na criacao.

        Returns
        -------
        Importacao
            Importacao encontrada.

        Raises
        ------
        KeyError
            Se a importacao nao existir (ou ja tiver sido descartada).
        """
        with self._trava:
            return self._itens[importacao_id]

    def corrigir(
        self, importacao_id: str, chave: str, campo: str, valor: str | None
    ) -> tuple[Importacao, Imovel, Alteracao]:
        """Aplica :func:`corrigir` com exclusao mutua entre requisicoes.

        Parameters
        ----------
        importacao_id : str
            Identificador da importacao.
        chave : str
            Chave do registro.
        campo : str
            Coluna a corrigir.
        valor : str or None
            Novo valor.

        Returns
        -------
        tuple
            ``(importacao, imovel, alteracao)`` depois da revalidacao.

        Raises
        ------
        KeyError
            Se a importacao ou o registro nao existirem.
        ErroCorrecao
            Se o campo nao puder ser editado.
        """
        with self._trava:
            importacao = self._itens[importacao_id]
            alteracao = corrigir(importacao, chave, campo, valor)
            return importacao, importacao.imoveis[chave], alteracao
