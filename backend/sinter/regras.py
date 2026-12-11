"""Regras de pre-validacao do piloto Sinter.

Cada regra devolve :class:`Pendencia` com o campo, o codigo da regra, a
mensagem e a evidencia observada. Pendencias ``cadastral`` bloqueiam o preparo
do envio. Pendencias ``mapa`` sao alertas do mapa local do piloto e nao
bloqueiam o cadastro.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from backend.sinter.dominios import (
    DESTINACAO_IMOVEL,
    TIPO_IMOVEL,
    TIPO_LOGRADOURO,
    TIPOS_DO_PILOTO,
    TP_ARQUITETONICO,
)
from backend.sinter.leitura import Lote

TipoPendencia = Literal["cadastral", "mapa"]
TipoCorrecao = Literal["valor", "remover", "nenhuma"]

FONTE_SINTER = "Modelo de dados do Sinter"
FONTE_MAPA = "Base do mapa do piloto (lotes.geojson)"


@dataclass(frozen=True)
class Campo:
    """Rotulos de interface e regra oficial de um campo.

    Attributes
    ----------
    rotulo : str
        Nome do campo para o servidor, por exemplo ``"CEP"``.
    rotulo_conferido : str
        Rotulo do campo de correcao, por exemplo ``"CEP conferido"``.
    placeholder : str
        Exemplo de formato exibido no campo de correcao.
    regra : str
        Resumo da regra oficial do campo, citado como fonte.
    """

    rotulo: str
    rotulo_conferido: str
    placeholder: str
    regra: str


CAMPOS: dict[str, Campo] = {
    "inscricaoImobiliaria": Campo(
        "Inscrição imobiliária",
        "Inscrição conferida",
        "",
        "DadosGeraisImovel.inscricaoImobiliaria: texto de até 45 caracteres, obrigatório",
    ),
    "tipoImovel": Campo(
        "Tipo do imóvel",
        "Tipo do imóvel conferido",
        "1 ou 2",
        "DadosGeraisImovel.tipoImovel: 1 territorial, 2 predial ou 3 bem de características "
        "especiais, obrigatório",
    ),
    "areaTerreno": Campo(
        "Área do terreno",
        "Área do terreno conferida (m²)",
        "0.00",
        "DadosGeraisImovel.areaTerreno: número com até 12 inteiros e 4 decimais, obrigatório",
    ),
    "temBairro": Campo(
        "Indicador de bairro",
        "Indicador de bairro conferido",
        "true ou false",
        "DadosGeraisImovel.temBairro: true ou false, obrigatório",
    ),
    "tipoLogradouro": Campo(
        "Tipo de logradouro",
        "Tipo de logradouro conferido",
        "250",
        "EnderecoImovel.tipoLogradouro: código do domínio oficial, obrigatório",
    ),
    "nomeLogradouro": Campo(
        "Nome do logradouro",
        "Nome do logradouro conferido",
        "",
        "EnderecoImovel.nomeLogradouro: texto de até 300 caracteres, obrigatório",
    ),
    "bairro": Campo(
        "Bairro",
        "Bairro conferido",
        "",
        "EnderecoImovel.bairro: texto de até 30 caracteres, obrigatório quando temBairro = true",
    ),
    "cep": Campo(
        "CEP",
        "CEP conferido",
        "00000000",
        "EnderecoImovel.cep: texto com 8 dígitos, obrigatório",
    ),
    "tpArquitetonico": Campo(
        "Tipo arquitetônico",
        "Tipo arquitetônico conferido",
        "1",
        "DadosGeraisImovel.tpArquitetonico: não informar para territorial, obrigatório para "
        "predial",
    ),
    "destinacaoImovel": Campo(
        "Destinação",
        "Destinação conferida",
        "1",
        "DadosGeraisImovel.destinacaoImovel: opcional para territorial, obrigatória para predial",
    ),
    "areaConstruida": Campo(
        "Área construída",
        "Área construída conferida (m²)",
        "0.00",
        "DadosGeraisImovel.areaConstruida: não informar para territorial, obrigatória para predial",
    ),
    "geolot": Campo(
        "Lote (geolot)",
        "Lote conferido",
        "",
        "geolot: chave municipal que liga o imóvel ao polígono; a associação oficial em DadosGeo "
        "usa identificadores do Sinter",
    ),
    "geometria": Campo(
        "Geometria do lote",
        "",
        "",
        "Polygon ou MultiPolygon válido e não vazio, em longitude/latitude (WGS84), ligado pelo "
        "geolot",
    ),
}
"""Metadados dos campos validados, por nome da coluna."""

CAMPOS_EDITAVEIS = frozenset(
    {
        "tipoImovel",
        "areaTerreno",
        "temBairro",
        "tipoLogradouro",
        "nomeLogradouro",
        "bairro",
        "cep",
        "tpArquitetonico",
        "destinacaoImovel",
        "areaConstruida",
    }
)
"""Campos que o servidor pode corrigir na revisao."""


@dataclass(frozen=True)
class Pendencia:
    """Problema encontrado por uma regra.

    Attributes
    ----------
    codigo : str
        Codigo da regra, por exemplo ``"CEP_AUSENTE"``.
    tipo : {"cadastral", "mapa"}
        ``cadastral`` bloqueia o preparo do envio; ``mapa`` e alerta do mapa.
    campo : str
        Coluna afetada, ou ``"geometria"`` para o poligono do lote.
    valor : str or None
        Valor atual do campo (``None`` quando vazio).
    resumo : str
        Rotulo curto para a lista, por exemplo ``"CEP ausente"``.
    mensagem : str
        Mensagem de validacao.
    acao : str
        Acao de correcao recomendada pela regra.
    evidencia : str or None
        O que foi observado nos arquivos importados.
    correcao : {"valor", "remover", "nenhuma"}
        Como o servidor corrige: informando um valor, retirando o valor ou,
        quando a correcao nao e feita na revisao, ``"nenhuma"``.
    fonte : str
        Regra oficial que fundamenta a pendencia.
    """

    codigo: str
    tipo: TipoPendencia
    campo: str
    valor: str | None
    resumo: str
    mensagem: str
    acao: str
    evidencia: str | None
    correcao: TipoCorrecao
    fonte: str


_DECIMAL = re.compile(r"[0-9]{1,12}(\.[0-9]{1,4})?")
_INTEIRO = re.compile(r"[0-9]{1,4}")
_CEP = re.compile(r"[0-9]{8}")


def validar_imovel(
    valores: Mapping[str, str | None],
    lote: Lote | None,
    *,
    inscricao_repetida: bool = False,
) -> list[Pendencia]:
    """Aplica as regras do piloto a um registro.

    Parameters
    ----------
    valores : Mapping of str to (str or None)
        Valores do registro em texto, com ``None`` para celulas vazias.
    lote : Lote or None
        Lote com o mesmo ``geolot``, ou ``None`` se nao houver poligono.
    inscricao_repetida : bool, optional
        ``True`` se a inscricao aparece em mais de um registro da importacao.

    Returns
    -------
    list of Pendencia
        Pendencias encontradas; lista vazia quando o registro passa nas
        regras testadas.
    """
    return [
        *_inscricao(valores, inscricao_repetida),
        *_tipo_imovel(valores),
        *_area_terreno(valores),
        *_endereco(valores),
        *_por_tipo(valores),
        *_mapa(valores, lote),
    ]


def _pendencia(
    codigo: str,
    campo: str,
    valor: str | None,
    resumo: str,
    mensagem: str,
    acao: str,
    *,
    evidencia: str | None = None,
    correcao: TipoCorrecao = "valor",
    tipo: TipoPendencia = "cadastral",
) -> Pendencia:
    """Monta uma pendencia citando a regra oficial do campo como fonte."""
    origem = FONTE_MAPA if tipo == "mapa" else FONTE_SINTER
    return Pendencia(
        codigo=codigo,
        tipo=tipo,
        campo=campo,
        valor=valor,
        resumo=resumo,
        mensagem=mensagem,
        acao=acao,
        evidencia=evidencia,
        correcao=correcao,
        fonte=f"{origem} · {CAMPOS[campo].regra}",
    )


def _codigo(valor: str | None) -> int | None:
    """Converta um codigo inteiro escrito em texto; ``None`` se nao for inteiro."""
    return int(valor) if valor is not None and _INTEIRO.fullmatch(valor) else None


def _area_valida(valor: str) -> bool:
    """Indica se a area e um numero positivo com ate 12 inteiros e 4 decimais."""
    return bool(_DECIMAL.fullmatch(valor)) and Decimal(valor) > 0


def _inscricao(valores: Mapping[str, str | None], repetida: bool) -> list[Pendencia]:
    """Confere presenca, tamanho e unicidade da inscricao imobiliaria."""
    valor = valores.get("inscricaoImobiliaria")
    campo = "inscricaoImobiliaria"
    if valor is None:
        return [
            _pendencia(
                "INSCRICAO_AUSENTE",
                campo,
                valor,
                "Inscrição ausente",
                "O registro não tem inscrição imobiliária.",
                "Confira a inscrição no cadastro municipal e importe o arquivo de novo.",
                correcao="nenhuma",
            )
        ]
    if len(valor) > 45:
        return [
            _pendencia(
                "INSCRICAO_TAMANHO",
                campo,
                valor,
                "Inscrição longa",
                f"A inscrição tem {len(valor)} caracteres; o limite é 45.",
                "Confira a inscrição no cadastro municipal e importe o arquivo de novo.",
                correcao="nenhuma",
            )
        ]
    if repetida:
        return [
            _pendencia(
                "INSCRICAO_DUPLICADA",
                campo,
                valor,
                "Inscrição repetida",
                "A mesma inscrição aparece em mais de um registro desta importação.",
                "Mantenha um registro por inscrição no arquivo e importe de novo.",
                evidencia=f"Inscrição {valor} repetida em imoveis.csv.",
                correcao="nenhuma",
            )
        ]
    return []


def _tipo_imovel(valores: Mapping[str, str | None]) -> list[Pendencia]:
    """Confere o tipo do imovel no dominio oficial e no escopo do piloto."""
    valor = valores.get("tipoImovel")
    codigo = _codigo(valor)
    acao = "Informe 1 (territorial) ou 2 (predial) conforme o cadastro municipal."
    if valor is None:
        return [
            _pendencia(
                "TIPO_IMOVEL_AUSENTE",
                "tipoImovel",
                valor,
                "Tipo do imóvel ausente",
                "O tipo do imóvel está vazio.",
                acao,
            )
        ]
    if codigo not in TIPO_IMOVEL:
        return [
            _pendencia(
                "TIPO_IMOVEL_INVALIDO",
                "tipoImovel",
                valor,
                "Tipo do imóvel inválido",
                f"O tipo do imóvel '{valor}' não existe no domínio oficial.",
                acao,
                evidencia="Domínio oficial: 1, 2 ou 3.",
            )
        ]
    if codigo not in TIPOS_DO_PILOTO:
        return [
            _pendencia(
                "TIPO_IMOVEL_FORA_DO_PILOTO",
                "tipoImovel",
                valor,
                "Tipo fora do piloto",
                f"O tipo {codigo} ({TIPO_IMOVEL[codigo].lower()}) não é coberto pelas regras do "
                "piloto.",
                "Revise o tipo no cadastro municipal. O piloto valida só os tipos 1 e 2.",
            )
        ]
    return []


def _area_terreno(valores: Mapping[str, str | None]) -> list[Pendencia]:
    """Confere a area do terreno, obrigatoria para todos os tipos."""
    valor = valores.get("areaTerreno")
    if valor is None:
        return [
            _pendencia(
                "AREA_TERRENO_AUSENTE",
                "areaTerreno",
                valor,
                "Área do terreno ausente",
                "A área do terreno está vazia.",
                "Informe a área do terreno em m² conforme o cadastro municipal, sem estimar.",
            )
        ]
    if not _area_valida(valor):
        return [
            _pendencia(
                "AREA_TERRENO_INVALIDA",
                "areaTerreno",
                valor,
                "Área do terreno inválida",
                f"A área do terreno '{valor}' não é um número positivo com até 12 inteiros e "
                "4 decimais.",
                "Confira a área no cadastro municipal e use ponto como separador decimal.",
            )
        ]
    return []


def _endereco(valores: Mapping[str, str | None]) -> list[Pendencia]:
    """Confere indicador de bairro, logradouro, bairro e CEP."""
    pendencias = []
    tem_bairro_texto = valores.get("temBairro")
    tem_bairro = {"true": True, "false": False}.get((tem_bairro_texto or "").lower())
    if tem_bairro_texto is None:
        pendencias.append(
            _pendencia(
                "TEM_BAIRRO_AUSENTE",
                "temBairro",
                None,
                "Indicador de bairro ausente",
                "O indicador temBairro está vazio.",
                "Informe true se o endereço tem bairro (divisão política) ou false se não tem.",
            )
        )
    elif tem_bairro is None:
        pendencias.append(
            _pendencia(
                "TEM_BAIRRO_INVALIDO",
                "temBairro",
                tem_bairro_texto,
                "Indicador de bairro inválido",
                f"temBairro = '{tem_bairro_texto}' não é true nem false.",
                "Use true ou false.",
            )
        )

    tipo_logradouro = valores.get("tipoLogradouro")
    if tipo_logradouro is None:
        pendencias.append(
            _pendencia(
                "TIPO_LOGRADOURO_AUSENTE",
                "tipoLogradouro",
                None,
                "Tipo de logradouro ausente",
                "O tipo de logradouro está vazio.",
                "Informe o código do tipo de logradouro (por exemplo, 250 para Rua).",
            )
        )
    elif _codigo(tipo_logradouro) not in TIPO_LOGRADOURO:
        pendencias.append(
            _pendencia(
                "TIPO_LOGRADOURO_INVALIDO",
                "tipoLogradouro",
                tipo_logradouro,
                "Tipo de logradouro inválido",
                f"O código '{tipo_logradouro}' não existe no domínio oficial de tipo de "
                "logradouro.",
                "Confira o tipo de via no cadastro municipal e use o código da tabela oficial.",
                evidencia="Domínio oficial: códigos de 1 a 311.",
            )
        )

    nome = valores.get("nomeLogradouro")
    if nome is None:
        pendencias.append(
            _pendencia(
                "NOME_LOGRADOURO_AUSENTE",
                "nomeLogradouro",
                None,
                "Logradouro ausente",
                "O nome do logradouro está vazio.",
                "Confira o endereço de localização no cadastro municipal.",
            )
        )
    elif len(nome) > 300:
        pendencias.append(
            _pendencia(
                "NOME_LOGRADOURO_TAMANHO",
                "nomeLogradouro",
                nome,
                "Logradouro longo",
                f"O nome do logradouro tem {len(nome)} caracteres; o limite é 300.",
                "Use o nome oficial do logradouro registrado no cadastro municipal.",
            )
        )

    bairro = valores.get("bairro")
    if bairro is None and tem_bairro:
        pendencias.append(
            _pendencia(
                "BAIRRO_AUSENTE",
                "bairro",
                None,
                "Bairro ausente",
                "O bairro está vazio, mas temBairro = true.",
                "Confira o bairro do endereço de localização no cadastro municipal. Se o "
                "endereço não tiver bairro, o indicador temBairro deve ser false.",
                evidencia="temBairro = true e bairro vazio no arquivo importado.",
            )
        )
    elif bairro is not None and len(bairro) > 30:
        pendencias.append(
            _pendencia(
                "BAIRRO_TAMANHO",
                "bairro",
                bairro,
                "Bairro longo",
                f"O bairro tem {len(bairro)} caracteres; o limite é 30.",
                "Use a forma do nome do bairro adotada pelo cadastro municipal.",
            )
        )

    cep = valores.get("cep")
    if cep is None:
        pendencias.append(
            _pendencia(
                "CEP_AUSENTE",
                "cep",
                None,
                "CEP ausente",
                "O CEP deste imóvel está vazio.",
                "Consulte o endereço de localização no cadastro municipal e confira o CEP de "
                "oito dígitos.",
                evidencia="Campo vazio no arquivo; nenhum outro dado da importação traz o CEP.",
            )
        )
    elif not _CEP.fullmatch(cep):
        digitos = sum(c in "0123456789" for c in cep)
        pendencias.append(
            _pendencia(
                "CEP_FORMATO",
                "cep",
                cep,
                "CEP inválido",
                f"O CEP '{cep}' não tem oito dígitos.",
                "Confira o CEP no cadastro municipal e informe os oito dígitos, sem hífen.",
                evidencia=(
                    f"O valor informado tem {digitos} dígito(s)."
                    if digitos == len(cep)
                    else "O valor informado tem caracteres que não são dígitos."
                ),
            )
        )
    return pendencias


def _por_tipo(valores: Mapping[str, str | None]) -> list[Pendencia]:
    """Confere os campos que dependem do tipo do imovel (territorial ou predial)."""
    codigo = _codigo(valores.get("tipoImovel"))
    area = valores.get("areaConstruida")
    arquitetonico = valores.get("tpArquitetonico")
    destinacao = valores.get("destinacaoImovel")
    pendencias = []
    if codigo == 1:
        if area is not None:
            pendencias.append(
                _pendencia(
                    "AREA_CONSTRUIDA_INDEVIDA",
                    "areaConstruida",
                    area,
                    "Área construída indevida",
                    f"Imóvel territorial (tipo 1) com área construída preenchida ({area} m²).",
                    "Retire a área construída: imóvel territorial não informa esse campo. Se "
                    "houver edificação, revise o tipo do imóvel no cadastro municipal.",
                    evidencia=f"tipoImovel = 1 e areaConstruida = {area}.",
                    correcao="remover",
                )
            )
        if arquitetonico is not None:
            pendencias.append(
                _pendencia(
                    "TP_ARQUITETONICO_INDEVIDO",
                    "tpArquitetonico",
                    arquitetonico,
                    "Tipo arquitetônico indevido",
                    f"Imóvel territorial (tipo 1) com tipo arquitetônico preenchido "
                    f"({arquitetonico}).",
                    "Retire o tipo arquitetônico: imóvel territorial não informa esse campo. Se "
                    "houver edificação, revise o tipo do imóvel no cadastro municipal.",
                    evidencia=f"tipoImovel = 1 e tpArquitetonico = {arquitetonico}.",
                    correcao="remover",
                )
            )
    elif codigo == 2:
        if area is None:
            pendencias.append(
                _pendencia(
                    "AREA_CONSTRUIDA_AUSENTE",
                    "areaConstruida",
                    None,
                    "Área construída ausente",
                    "Imóvel predial (tipo 2) sem área construída.",
                    "Informe a área construída da unidade conforme o cadastro municipal. Não "
                    "estime o valor.",
                    evidencia="tipoImovel = 2 e areaConstruida vazia no arquivo importado.",
                )
            )
        elif not _area_valida(area):
            pendencias.append(
                _pendencia(
                    "AREA_CONSTRUIDA_INVALIDA",
                    "areaConstruida",
                    area,
                    "Área construída inválida",
                    f"A área construída '{area}' não é um número positivo com até 12 inteiros "
                    "e 4 decimais.",
                    "Confira a área no cadastro municipal e use ponto como separador decimal.",
                )
            )
        if arquitetonico is None:
            pendencias.append(
                _pendencia(
                    "TP_ARQUITETONICO_AUSENTE",
                    "tpArquitetonico",
                    None,
                    "Tipo arquitetônico ausente",
                    "Imóvel predial (tipo 2) sem tipo arquitetônico.",
                    "Informe o código do tipo arquitetônico (por exemplo, 1 para Casa) conforme "
                    "o cadastro municipal.",
                )
            )
        elif _codigo(arquitetonico) not in TP_ARQUITETONICO:
            pendencias.append(
                _pendencia(
                    "TP_ARQUITETONICO_INVALIDO",
                    "tpArquitetonico",
                    arquitetonico,
                    "Tipo arquitetônico inválido",
                    f"O código '{arquitetonico}' não existe no domínio de tipo arquitetônico.",
                    "Use um código da tabela oficial (1 a 11) conforme o cadastro municipal.",
                )
            )
    if codigo == 2 and destinacao is None:
        pendencias.append(
            _pendencia(
                "DESTINACAO_AUSENTE",
                "destinacaoImovel",
                None,
                "Destinação ausente",
                "Imóvel predial (tipo 2) sem destinação.",
                "Informe o código da destinação (por exemplo, 1 para Residencial) conforme o "
                "cadastro municipal.",
            )
        )
    elif (
        codigo in TIPOS_DO_PILOTO
        and destinacao is not None
        and _codigo(destinacao) not in DESTINACAO_IMOVEL
    ):
        pendencias.append(
            _pendencia(
                "DESTINACAO_INVALIDA",
                "destinacaoImovel",
                destinacao,
                "Destinação inválida",
                f"O código '{destinacao}' não existe no domínio de destinação do imóvel.",
                "Use um código da tabela oficial conforme o cadastro municipal.",
            )
        )
    return pendencias


def _mapa(valores: Mapping[str, str | None], lote: Lote | None) -> list[Pendencia]:
    """Gera os alertas do mapa: geolot ausente, poligono ausente ou invalido."""
    geolot = valores.get("geolot")
    if geolot is None:
        return [
            _pendencia(
                "GEOLOT_AUSENTE",
                "geolot",
                None,
                "Lote sem geolot",
                "O imóvel não tem geolot para ligar ao mapa.",
                "O imóvel continua na lista. Informe o geolot no cadastro municipal e importe "
                "de novo.",
                correcao="nenhuma",
                tipo="mapa",
            )
        ]
    if lote is None:
        return [
            _pendencia(
                "POLIGONO_AUSENTE",
                "geometria",
                "sem polígono",
                "Lote sem geometria",
                f"O lote {geolot} não tem polígono em lotes.geojson.",
                "O imóvel continua na lista, mas não aparece no mapa. Inclua o polígono do lote "
                "na base do mapa e importe de novo.",
                evidencia=f"Nenhuma feição de lotes.geojson tem geolot = {geolot}.",
                correcao="nenhuma",
                tipo="mapa",
            )
        ]
    if not lote.valido:
        return [
            _pendencia(
                "GEOMETRIA_INVALIDA",
                "geometria",
                "inválida",
                "Geometria inválida",
                f"O polígono do lote {geolot} não pôde ser usado: {lote.erro}.",
                "O imóvel continua na lista. Corrija o polígono na base do mapa e importe de novo.",
                evidencia=lote.erro,
                correcao="nenhuma",
                tipo="mapa",
            )
        ]
    return []
