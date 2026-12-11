"""Regras do Sinter versionadas em JSON e validacao dos campos cadastrais.

Os arquivos ficam em ``backend/sinter/regras/``:

* ``regras_sinter.json``: regras com campo, verificacao, severidade e fonte.
* ``dominios_sinter.json``: tabelas de dominio do Sinter (tipo do imovel,
  tipo arquitetonico).
* ``dominio_municipal.json``: de-para dos tipos municipais para o Sinter.

O de-para e conferido ao carregar (cada tipo municipal precisa apontar
para um ``tipoImovel`` existente) e aplicado antes das regras
condicionais: sem enquadramento, as regras que dependem da natureza do
imovel (territorial ou predial) nao rodam.
"""

from __future__ import annotations

import json
import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field, replace
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

PASTA_REGRAS = Path(__file__).resolve().parent / "regras"
SEVERIDADES = ("erro", "alerta", "aviso")
CATEGORIAS = ("cadastral", "mapa")
NATUREZAS = ("territorial", "predial")
VERIFICACOES_CADASTRAIS = (
    "de_para",
    "obrigatorio",
    "obrigatorio_se",
    "unica",
    "numero_positivo",
    "dominio",
    "vazio",
    "regex",
)
VERIFICACOES_GEO = ("geo_vinculo", "geo_geometria", "geo_area")
CRS_METRICO_PADRAO = "EPSG:31982"
"""SIRGAS 2000 / UTM zona 22S, que cobre Sao Bento do Sul (SC)."""
COLUNA_TIPO_SINTER = "tipo_imovel"
"""Coluna ``tipoImovel`` quando o arquivo ja vem no leiaute do Sinter."""
NATUREZA_POR_TIPO_SINTER = {"1": "territorial", "2": "predial"}
"""``tipoImovel`` com regras condicionais no recorte (3 = BICE fica sem enquadramento)."""


class ErroRegras(ValueError):
    """Arquivo de regras ou de dominio ausente, malformado ou inconsistente."""


@dataclass(frozen=True)
class Fonte:
    """Origem oficial de uma regra.

    Attributes
    ----------
    titulo : str
        Documento e secao.
    url : str
        Endereco publico; vazio quando a fonte e a especificacao do projeto.
    trecho : str
        Trecho aplicavel, curto.
    """

    titulo: str
    url: str
    trecho: str

    def para_dict(self) -> dict[str, str]:
        """Serializa para a API.

        Returns
        -------
        dict of str to str
            ``titulo``, ``url`` e ``trecho``.
        """
        return {"titulo": self.titulo, "url": self.url, "trecho": self.trecho}


@dataclass(frozen=True)
class Regra:
    """Regra de validacao carregada do JSON.

    Attributes
    ----------
    id : str
        Identificador estavel (``PRED-001``), usado como id da pendencia.
    campo : str
        Coluna do CSV municipal verificada.
    campo_sinter : str
        Nome do campo no payload do Sinter.
    rotulo : str
        Nome legivel do campo.
    aplica_a : tuple of str
        ``("todos",)`` ou naturezas (``"territorial"``, ``"predial"``).
    verificacao : str
        Tipo de checagem (ver ``VERIFICACOES_CADASTRAIS`` e ``VERIFICACOES_GEO``).
    parametros : dict
        Parametros da checagem.
    exigir_coluna : bool
        ``True``: coluna ausente no CSV conta como campo vazio. ``False``:
        a regra nao roda e o campo entra em "nao verificados".
    severidade : str
        ``erro``, ``alerta`` ou ``aviso``.
    categoria : str
        ``cadastral`` ou ``mapa``.
    mensagens : dict of str to str
        Mensagem por motivo (``ausente``, ``invalido``, ``preenchido``...).
    acao : str
        O que o servidor deve conferir.
    fonte : Fonte
        Trecho oficial aplicavel.
    """

    id: str
    campo: str
    campo_sinter: str
    rotulo: str
    aplica_a: tuple[str, ...]
    verificacao: str
    parametros: dict[str, object]
    exigir_coluna: bool
    severidade: str
    categoria: str
    mensagens: dict[str, str]
    acao: str
    fonte: Fonte

    @property
    def geografica(self) -> bool:
        """``True`` se a regra e checada pelo modulo de geoprocessamento."""
        return self.verificacao in VERIFICACOES_GEO

    def aplica(self, natureza: str | None) -> bool:
        """Indica se a regra vale para a natureza do imovel.

        Parameters
        ----------
        natureza : str or None
            ``territorial``, ``predial`` ou ``None`` (sem de-para).

        Returns
        -------
        bool
            ``True`` para regras de ``todos`` ou da natureza informada.
        """
        return "todos" in self.aplica_a or natureza in self.aplica_a


@dataclass(frozen=True)
class Enquadramento:
    """Resultado do de-para de um tipo municipal.

    Attributes
    ----------
    codigo_municipal : str
        Valor de ``tipo_cadastro`` no CSV.
    descricao : str
        Nome do tipo no cadastro municipal.
    tipo_imovel_sinter : int or None
        ``tipoImovel`` do Sinter; ``None`` quando nao ha enquadramento.
    natureza : str or None
        ``territorial`` ou ``predial``; ``None`` quando nao ha enquadramento.
    observacao : str
        Nota do de-para.
    """

    codigo_municipal: str
    descricao: str
    tipo_imovel_sinter: int | None
    natureza: str | None
    observacao: str = ""

    def para_dict(self) -> dict[str, object]:
        """Serializa para a API.

        Returns
        -------
        dict
            Campos do enquadramento.
        """
        return {
            "codigo_municipal": self.codigo_municipal,
            "descricao": self.descricao,
            "tipo_imovel_sinter": self.tipo_imovel_sinter,
            "natureza": self.natureza,
            "observacao": self.observacao,
        }


@dataclass(frozen=True)
class Pendencia:
    """Problema encontrado em um imovel.

    Attributes
    ----------
    id : str
        Id da regra que gerou a pendencia (unico por imovel).
    campo : str
        Coluna do CSV.
    campo_sinter : str
        Campo do Sinter.
    rotulo : str
        Nome legivel do campo.
    valor_observado : str or None
        Valor lido; ``None`` quando a coluna nao existe no arquivo.
    severidade : str
        ``erro``, ``alerta`` ou ``aviso``.
    categoria : str
        ``cadastral`` ou ``mapa``.
    mensagem : str
        Descricao curta.
    acao : str
        O que conferir.
    fonte : Fonte
        Trecho oficial.
    """

    id: str
    campo: str
    campo_sinter: str
    rotulo: str
    valor_observado: str | None
    severidade: str
    categoria: str
    mensagem: str
    acao: str
    fonte: Fonte

    @property
    def regra(self) -> str:
        """Id da regra (igual ao ``id`` da pendencia)."""
        return self.id

    def para_dict(self) -> dict[str, object]:
        """Serializa para a API.

        Returns
        -------
        dict
            Campo, valor observado, regra, severidade, fonte e demais dados.
        """
        return {
            "id": self.id,
            "regra": self.regra,
            "campo": self.campo,
            "campo_sinter": self.campo_sinter,
            "rotulo": self.rotulo,
            "valor_observado": self.valor_observado,
            "severidade": self.severidade,
            "categoria": self.categoria,
            "mensagem": self.mensagem,
            "acao": self.acao,
            "fonte": self.fonte.para_dict(),
        }


def criar_pendencia(regra: Regra, motivo: str, valor: str | None) -> Pendencia:
    """Monta a pendencia de uma regra para o motivo informado.

    Parameters
    ----------
    regra : Regra
        Regra violada.
    motivo : str
        Chave em ``regra.mensagens``.
    valor : str or None
        Valor observado.

    Returns
    -------
    Pendencia
        Pendencia pronta para a API.
    """
    return Pendencia(
        id=regra.id,
        campo=regra.campo,
        campo_sinter=regra.campo_sinter,
        rotulo=regra.rotulo,
        valor_observado=valor,
        severidade=regra.severidade,
        categoria=regra.categoria,
        mensagem=regra.mensagens.get(motivo, regra.rotulo),
        acao=regra.acao,
        fonte=regra.fonte,
    )


@dataclass(frozen=True)
class ConjuntoRegras:
    """Regras, dominios e de-para de uma versao.

    Attributes
    ----------
    versao : str
        Versao das regras, gravada em cada importacao.
    regras : tuple of Regra
        Regras na ordem do JSON.
    campo_de_para : str
        Coluna municipal com o tipo do imovel.
    de_para : dict of str to Enquadramento
        Tipo municipal para enquadramento no Sinter.
    dominios : dict of str to dict
        Tabelas de dominio do Sinter (``codigo -> descricao``).
    municipio : str
        Municipio do de-para.
    """

    versao: str
    regras: tuple[Regra, ...]
    campo_de_para: str
    de_para: dict[str, Enquadramento]
    dominios: dict[str, dict[str, str]]
    municipio: str
    _por_id: dict[str, Regra] = field(default_factory=dict, repr=False, compare=False)

    def __post_init__(self) -> None:
        """Indexa as regras por id.

        Returns
        -------
        None
        """
        self._por_id.update({r.id: r for r in self.regras})

    @classmethod
    def carregar(cls, pasta: str | Path = PASTA_REGRAS) -> ConjuntoRegras:
        """Carrega e confere os tres arquivos JSON.

        Parameters
        ----------
        pasta : str or Path, optional
            Pasta com ``regras_sinter.json``, ``dominios_sinter.json`` e
            ``dominio_municipal.json``.

        Returns
        -------
        ConjuntoRegras
            Regras prontas para validar.

        Raises
        ------
        ErroRegras
            Se algum arquivo faltar, tiver campo invalido, id repetido, ou se
            o de-para apontar para um ``tipoImovel`` fora do dominio do Sinter.
        """
        pasta = Path(pasta)
        bruto_regras = _ler_json(pasta / "regras_sinter.json")
        bruto_dominios = _ler_json(pasta / "dominios_sinter.json")
        bruto_municipal = _ler_json(pasta / "dominio_municipal.json")
        try:
            dominios = {
                nome: {str(k): str(v) for k, v in tabela.items()}
                for nome, tabela in bruto_dominios["dominios"].items()
            }
            regras = tuple(_regra(r) for r in bruto_regras["regras"])
            de_para_bruto = bruto_municipal["de_para"]
            campo_de_para = str(de_para_bruto["campo_origem"])
            de_para = {
                str(codigo): Enquadramento(
                    codigo_municipal=str(codigo),
                    descricao=str(item["descricao"]),
                    tipo_imovel_sinter=item.get("tipo_imovel_sinter"),
                    natureza=item.get("natureza"),
                    observacao=str(item.get("observacao", "")),
                )
                for codigo, item in de_para_bruto["valores"].items()
            }
            versao = str(bruto_regras["versao"])
            municipio = str(bruto_municipal.get("municipio", ""))
        except (KeyError, TypeError, AttributeError) as erro:
            raise ErroRegras(f"Estrutura invalida nos arquivos de regras: {erro!r}") from erro

        ids = [r.id for r in regras]
        repetidos = sorted({i for i in ids if ids.count(i) > 1})
        if repetidos:
            raise ErroRegras(f"Ids de regra repetidos: {repetidos}")
        for regra in regras:
            if regra.verificacao == "dominio":
                nome = regra.parametros.get("dominio")
                if nome not in dominios:
                    raise ErroRegras(f"{regra.id}: dominio desconhecido {nome!r}")
        tipos_sinter = dominios.get("tipo_imovel", {})
        for enq in de_para.values():
            if enq.tipo_imovel_sinter is None:
                if enq.natureza is not None:
                    raise ErroRegras(f"De-para {enq.codigo_municipal}: natureza sem tipoImovel")
                continue
            if str(enq.tipo_imovel_sinter) not in tipos_sinter:
                raise ErroRegras(
                    f"De-para {enq.codigo_municipal}: tipoImovel {enq.tipo_imovel_sinter} "
                    "fora do dominio do Sinter"
                )
            if enq.natureza not in NATUREZAS:
                raise ErroRegras(
                    f"De-para {enq.codigo_municipal}: natureza {enq.natureza!r} invalida"
                )
        return cls(versao, regras, campo_de_para, de_para, dominios, municipio)

    def regra(self, regra_id: str) -> Regra | None:
        """Busca uma regra pelo id.

        Parameters
        ----------
        regra_id : str
            Id da regra.

        Returns
        -------
        Regra or None
            A regra, ou ``None`` se nao existir.
        """
        return self._por_id.get(regra_id)

    def enquadrar(self, valor: str | None) -> Enquadramento | None:
        """Aplica o de-para ao tipo municipal.

        Parameters
        ----------
        valor : str or None
            Valor de ``tipo_cadastro``.

        Returns
        -------
        Enquadramento or None
            Enquadramento do tipo; ``None`` se o valor nao estiver no de-para.
        """
        if valor is None:
            return None
        return self.de_para.get(_texto_inteiro(valor))

    def coluna_tipo(self, colunas: Collection[str]) -> str:
        """Escolhe a coluna que define o tipo do imovel no arquivo.

        Parameters
        ----------
        colunas : Collection of str
            Colunas do arquivo.

        Returns
        -------
        str
            ``campo_de_para`` (leiaute municipal) se existir; senao
            ``tipo_imovel`` (leiaute do Sinter) se existir; senao ``campo_de_para``.
        """
        if self.campo_de_para in colunas:
            return self.campo_de_para
        if COLUNA_TIPO_SINTER in colunas:
            return COLUNA_TIPO_SINTER
        return self.campo_de_para

    def enquadrar_imovel(
        self, campos: Mapping[str, str], colunas: Collection[str]
    ) -> Enquadramento | None:
        """Enquadra o imovel no Sinter pelo tipo municipal ou pelo ``tipoImovel``.

        Com o tipo municipal, aplica o de-para. Com ``tipoImovel`` (arquivo ja
        no leiaute do Sinter), confere o valor no dominio do Sinter.

        Parameters
        ----------
        campos : Mapping of str to str
            Valores do imovel.
        colunas : Collection of str
            Colunas do arquivo.

        Returns
        -------
        Enquadramento or None
            Enquadramento, ou ``None`` se o tipo estiver vazio ou fora do dominio.
        """
        coluna = self.coluna_tipo(colunas)
        valor = campos.get(coluna)
        if coluna == self.campo_de_para:
            return self.enquadrar(valor)
        if valor is None or not valor.strip():
            return None
        codigo = _texto_inteiro(valor)
        descricao = self.dominios.get("tipo_imovel", {}).get(codigo)
        if descricao is None:
            return None
        return Enquadramento(
            codigo_municipal=codigo,
            descricao=f"tipoImovel {codigo} ({descricao})",
            tipo_imovel_sinter=int(codigo),
            natureza=NATUREZA_POR_TIPO_SINTER.get(codigo),
            observacao="Tipo informado no leiaute do Sinter; de-para municipal dispensado.",
        )

    @property
    def crs_metrico(self) -> str:
        """Sistema em metros usado para comparar areas (parametro de ``geo_area``)."""
        for regra in self.regras:
            if regra.verificacao == "geo_area":
                return str(regra.parametros.get("crs_metrico", CRS_METRICO_PADRAO))
        return CRS_METRICO_PADRAO

    @property
    def campos_editaveis(self) -> frozenset[str]:
        """Campos que o servidor pode corrigir pela API.

        A inscricao e o geolot ficam de fora: sao as chaves da unidade e do
        vinculo com o lote.
        """
        campos = {r.campo for r in self.regras if not r.geografica}
        campos |= {"area_terreno", COLUNA_TIPO_SINTER}
        return frozenset(campos - {"inscricao_imobiliaria", "geolot"})


def interpretar_numero(texto: str | None) -> Decimal | None:
    """Converta texto em numero, aceitando ponto ou virgula decimal.

    Parameters
    ----------
    texto : str or None
        Valor lido do CSV.

    Returns
    -------
    Decimal or None
        O numero, ou ``None`` se o texto for vazio, nao numerico ou infinito.
    """
    if texto is None:
        return None
    t = texto.strip()
    if not t:
        return None
    if "," in t and "." not in t:
        t = t.replace(",", ".")
    try:
        numero = Decimal(t)
    except InvalidOperation:
        return None
    return numero if numero.is_finite() else None


def validar_cadastro(
    campos: Mapping[str, str],
    colunas: Collection[str],
    regras: ConjuntoRegras,
    inscricao_duplicada: bool = False,
) -> tuple[Enquadramento | None, list[Pendencia], list[str]]:
    """Aplica as regras cadastrais a um imovel.

    Parameters
    ----------
    campos : Mapping of str to str
        Valores do imovel, como texto.
    colunas : Collection of str
        Colunas presentes no arquivo (ou acrescentadas por correcao).
    regras : ConjuntoRegras
        Regras carregadas.
    inscricao_duplicada : bool, optional
        ``True`` se a inscricao ja apareceu em outra linha do arquivo.

    Returns
    -------
    tuple
        ``(enquadramento, pendencias, nao_verificados)``. ``nao_verificados``
        lista os campos de regras que nao rodaram porque a coluna nao existe
        no arquivo (dependem de fonte complementar).
    """
    coluna_tipo = regras.coluna_tipo(colunas)
    enquadramento = regras.enquadrar_imovel(campos, colunas)
    natureza = enquadramento.natureza if enquadramento else None
    pendencias: list[Pendencia] = []
    nao_verificados: list[str] = []
    for regra in regras.regras:
        if regra.geografica:
            continue
        valor = campos.get(regra.campo) if regra.campo in colunas else None
        if regra.verificacao == "de_para":
            if natureza is None:
                valor_tipo = campos.get(coluna_tipo) if coluna_tipo in colunas else None
                vazio = not (valor_tipo or "").strip()
                p = criar_pendencia(regra, "ausente" if vazio else "invalido", valor_tipo)
                pendencias.append(replace(p, campo=coluna_tipo))
            continue
        if "todos" not in regra.aplica_a and (natureza is None or not regra.aplica(natureza)):
            continue
        if regra.campo not in colunas and not regra.exigir_coluna:
            if regra.severidade != "aviso" and regra.campo not in nao_verificados:
                nao_verificados.append(regra.campo)
            continue
        motivo = _verificar(regra, valor, regras, inscricao_duplicada, campos)
        if motivo:
            pendencias.append(criar_pendencia(regra, motivo, valor))
    return enquadramento, pendencias, nao_verificados


def status_de(pendencias: Collection[Pendencia]) -> str:
    """Resume as pendencias de um imovel.

    Parameters
    ----------
    pendencias : Collection of Pendencia
        Pendencias cadastrais e de mapa.

    Returns
    -------
    str
        ``pendente`` (algum erro), ``alerta`` (algum alerta, nenhum erro) ou
        ``passou`` (passou nas regras testadas; avisos nao bloqueiam).
    """
    severidades = {p.severidade for p in pendencias}
    if "erro" in severidades:
        return "pendente"
    if "alerta" in severidades:
        return "alerta"
    return "passou"


def _verificar(
    regra: Regra,
    valor: str | None,
    regras: ConjuntoRegras,
    duplicada: bool,
    campos: Mapping[str, str],
) -> str | None:
    """Roda a checagem cadastral da regra.

    Parameters
    ----------
    regra : Regra
        Regra cadastral.
    valor : str or None
        Valor do campo; ``None`` se a coluna nao existir.
    regras : ConjuntoRegras
        Regras carregadas (para as tabelas de dominio).
    duplicada : bool
        Inscricao repetida no arquivo.
    campos : Mapping of str to str
        Valores do imovel (para regras condicionadas a outro campo).

    Returns
    -------
    str or None
        Motivo da falha (chave de ``regra.mensagens``) ou ``None`` se passou.

    Raises
    ------
    ErroRegras
        Se a verificacao for desconhecida.
    """
    texto = (valor or "").strip()
    p = regra.parametros
    if regra.verificacao == "obrigatorio":
        if not texto:
            return "ausente"
        maximo = p.get("tamanho_maximo")
        return "invalido" if isinstance(maximo, int) and len(texto) > maximo else None
    if regra.verificacao == "obrigatorio_se":
        condicao = (campos.get(str(p.get("campo_condicao"))) or "").strip().lower()
        aceitos = [str(v).lower() for v in p.get("valores", [])]
        if condicao not in aceitos:
            return None
        if not texto:
            return "ausente"
        maximo = p.get("tamanho_maximo")
        return "invalido" if isinstance(maximo, int) and len(texto) > maximo else None
    if regra.verificacao == "unica":
        return "invalido" if duplicada and texto else None
    if regra.verificacao == "numero_positivo":
        return _verificar_numero(texto, p)
    if regra.verificacao == "dominio":
        if not texto:
            return "ausente"
        tabela = regras.dominios[str(p["dominio"])]
        return None if _codigo_dominio(texto, tabela) else "invalido"
    if regra.verificacao == "vazio":
        if not texto:
            return None
        numero = interpretar_numero(texto)
        if p.get("zero_conta_como_vazio") and numero is not None and numero == 0:
            return None
        return "preenchido"
    if regra.verificacao == "regex":
        if not texto:
            return "ausente"
        return None if re.fullmatch(str(p["padrao"]), texto) else "invalido"
    raise ErroRegras(f"{regra.id}: verificacao desconhecida {regra.verificacao!r}")


def _verificar_numero(texto: str, p: Mapping[str, object]) -> str | None:
    """Checa numero positivo com limite de casas inteiras e decimais.

    Parameters
    ----------
    texto : str
        Valor sem espacos nas pontas.
    p : Mapping
        Parametros ``inteiros``, ``decimais`` e ``zero_conta_como_vazio``.

    Returns
    -------
    str or None
        ``ausente``, ``invalido`` ou ``None``.
    """
    if not texto:
        return "ausente"
    numero = interpretar_numero(texto)
    if numero is None:
        return "invalido"
    if numero == 0 and p.get("zero_conta_como_vazio"):
        return "ausente"
    if numero <= 0:
        return "invalido"
    inteiros, decimais = p.get("inteiros"), p.get("decimais")
    if isinstance(inteiros, int) and len(str(int(numero))) > inteiros:
        return "invalido"
    expoente = numero.normalize().as_tuple().exponent
    if isinstance(decimais, int) and isinstance(expoente, int) and -expoente > decimais:
        return "invalido"
    return None


def _texto_inteiro(valor: str) -> str:
    """Normaliza um codigo numerico: ``"2.0"`` e ``" 2 "`` viram ``"2"``.

    Parameters
    ----------
    valor : str
        Codigo lido do arquivo.

    Returns
    -------
    str
        Codigo sem espacos e sem casas decimais zeradas.
    """
    texto = valor.strip()
    numero = interpretar_numero(texto)
    if numero is not None and numero == numero.to_integral_value():
        return str(int(numero))
    return texto


def _codigo_dominio(texto: str, tabela: Mapping[str, str]) -> str | None:
    """Acha o codigo na tabela aceitando ``2`` para ``02``.

    Parameters
    ----------
    texto : str
        Codigo informado.
    tabela : Mapping of str to str
        Tabela de dominio.

    Returns
    -------
    str or None
        Codigo da tabela, ou ``None`` se nao existir.
    """
    if texto in tabela:
        return texto
    if texto.isdigit():
        for codigo in tabela:
            if codigo.isdigit() and int(codigo) == int(texto):
                return codigo
    return None


def _regra(bruta: Mapping[str, Any]) -> Regra:
    """Converta e confira uma regra do JSON.

    Parameters
    ----------
    bruta : Mapping
        Objeto da lista ``regras``.

    Returns
    -------
    Regra
        Regra validada.

    Raises
    ------
    ErroRegras
        Se verificacao, severidade, categoria, ``aplica_a`` ou fonte forem invalidos.
    """
    fonte = bruta["fonte"]
    if not isinstance(fonte, Mapping):
        raise ErroRegras(f"Regra {bruta.get('id')}: fonte invalida")
    regra = Regra(
        id=str(bruta["id"]),
        campo=str(bruta["campo"]),
        campo_sinter=str(bruta["campo_sinter"]),
        rotulo=str(bruta["rotulo"]),
        aplica_a=tuple(str(a) for a in bruta["aplica_a"]),
        verificacao=str(bruta["verificacao"]),
        parametros=dict(bruta.get("parametros") or {}),
        exigir_coluna=bool(bruta.get("exigir_coluna", True)),
        severidade=str(bruta["severidade"]),
        categoria=str(bruta["categoria"]),
        mensagens={str(k): str(v) for k, v in dict(bruta["mensagens"]).items()},
        acao=str(bruta["acao"]),
        fonte=Fonte(str(fonte["titulo"]), str(fonte.get("url", "")), str(fonte["trecho"])),
    )
    if regra.verificacao not in VERIFICACOES_CADASTRAIS + VERIFICACOES_GEO:
        raise ErroRegras(f"{regra.id}: verificacao desconhecida {regra.verificacao!r}")
    if regra.severidade not in SEVERIDADES:
        raise ErroRegras(f"{regra.id}: severidade invalida {regra.severidade!r}")
    if regra.categoria not in CATEGORIAS:
        raise ErroRegras(f"{regra.id}: categoria invalida {regra.categoria!r}")
    invalidas = [a for a in regra.aplica_a if a != "todos" and a not in NATUREZAS]
    if not regra.aplica_a or invalidas:
        raise ErroRegras(f"{regra.id}: aplica_a invalido {regra.aplica_a!r}")
    return regra


def _ler_json(caminho: Path) -> dict:
    """Le um arquivo JSON em UTF-8.

    Parameters
    ----------
    caminho : Path
        Arquivo.

    Returns
    -------
    dict
        Conteudo.

    Raises
    ------
    ErroRegras
        Se o arquivo nao existir ou nao for JSON valido.
    """
    try:
        return json.loads(caminho.read_text(encoding="utf-8"))
    except FileNotFoundError as erro:
        raise ErroRegras(f"Arquivo de regras ausente: {caminho}") from erro
    except json.JSONDecodeError as erro:
        raise ErroRegras(f"JSON invalido em {caminho.name}: {erro}") from erro
