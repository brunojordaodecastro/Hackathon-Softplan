"""Servico do pre-validador Sinter: importa, valida, corrige e revalida imoveis.

O servico nao depende do Neo4j diretamente: recebe um repositorio com a
interface :class:`Repositorio` (o real e
:class:`~backend.sinter.repositorio.RepositorioSinter`).
"""

from __future__ import annotations

import uuid
from collections import Counter
from dataclasses import dataclass, field
from typing import Protocol

from backend.sinter.geo import LoteGeo, extensao, ler_geojson, validar_geo
from backend.sinter.importacao import ler_cadastro
from backend.sinter.modelos import Correcao, ImovelArmazenado, NovaImportacao, Referencia
from backend.sinter.regras import (
    ConjuntoRegras,
    Enquadramento,
    Pendencia,
    status_de,
    validar_cadastro,
)

ROTULOS_STATUS = {
    "pendente": "Com pendência",
    "alerta": "Alerta de mapa",
    "passou": "Passou nas regras testadas",
}
MAX_VALOR = 300
MAX_FONTE = 300
MAX_OBSERVACAO = 1000


class ErroSinter(ValueError):
    """Pedido invalido (arquivo, campo ou valor)."""


class NaoEncontrado(LookupError):
    """Importacao ou imovel inexistente."""


class Repositorio(Protocol):
    """Interface do repositorio usada pelo servico."""

    def salvar_importacao(self, importacao: NovaImportacao) -> None:
        """Grava a importacao."""
        ...

    def obter_importacao(self, importacao_id: str) -> dict[str, object] | None:
        """Metadados da importacao."""
        ...

    def listar_imoveis(self, importacao_id: str) -> list[ImovelArmazenado]:
        """Imoveis da importacao."""
        ...

    def obter_imovel(self, importacao_id: str, identificador: str) -> ImovelArmazenado | None:
        """Um imovel."""
        ...

    def listar_lotes(self, importacao_id: str) -> list[LoteGeo]:
        """Lotes da importacao."""
        ...

    def registrar_correcao(
        self,
        importacao_id: str,
        identificador: str,
        campo: str,
        valor_esperado: str | None,
        valor_novo: str,
        fonte: str,
        observacao: str,
        status_antes: str,
        status_depois: str,
    ) -> Correcao:
        """Grava a correcao."""
        ...

    def vizinhos(
        self, importacao_id: str, identificador: str, raio_m: float = 200.0, limite: int = 5
    ) -> list[dict[str, object]]:
        """Lotes proximos."""
        ...


@dataclass(frozen=True)
class ArquivoRecebido:
    """Arquivo enviado pelo front.

    Attributes
    ----------
    nome : str
        Nome original.
    dados : bytes
        Conteudo.
    """

    nome: str
    dados: bytes


@dataclass
class Avaliacao:
    """Resultado da validacao de um imovel.

    Attributes
    ----------
    enquadramento : Enquadramento or None
        De-para do tipo municipal.
    pendencias : list of Pendencia
        Pendencias cadastrais e de mapa.
    nao_verificados : list of str
        Campos sem coluna no arquivo (dependem de fonte complementar).
    status : str
        ``pendente``, ``alerta`` ou ``passou``.
    """

    enquadramento: Enquadramento | None
    pendencias: list[Pendencia] = field(default_factory=list)
    nao_verificados: list[str] = field(default_factory=list)
    status: str = "passou"

    def pendencia(self, pendencia_id: str) -> Pendencia | None:
        """Busca uma pendencia pelo id.

        Parameters
        ----------
        pendencia_id : str
            Id da regra.

        Returns
        -------
        Pendencia or None
            A pendencia, ou ``None`` se o imovel nao a tiver.
        """
        return next((p for p in self.pendencias if p.id == pendencia_id), None)


class ServicoSinter:
    """Regras de negocio do pre-validador.

    Parameters
    ----------
    repositorio : Repositorio
        Persistencia (Neo4j na aplicacao, memoria nos testes).
    regras : ConjuntoRegras
        Regras versionadas.
    """

    def __init__(self, repositorio: Repositorio, regras: ConjuntoRegras) -> None:
        self.repositorio = repositorio
        self.regras = regras

    def avaliar(self, imovel: ImovelArmazenado) -> Avaliacao:
        """Valida um imovel (regras cadastrais e de mapa).

        Parameters
        ----------
        imovel : ImovelArmazenado
            Imovel com o lote resolvido.

        Returns
        -------
        Avaliacao
            Enquadramento, pendencias e status.
        """
        enquadramento, pendencias, nao_verificados = validar_cadastro(
            imovel.campos, imovel.colunas, self.regras, imovel.duplicada
        )
        pendencias += validar_geo(imovel.campos, imovel.lote, self.regras)
        return Avaliacao(enquadramento, pendencias, nao_verificados, status_de(pendencias))

    def importar(
        self,
        cadastro: ArquivoRecebido,
        lotes: ArquivoRecebido,
        referencia: ArquivoRecebido | None = None,
    ) -> dict[str, object]:
        """Le o CSV e o GeoJSON, cruza por geolot, valida e grava.

        Parameters
        ----------
        cadastro : ArquivoRecebido
            ``cadastro_imobiliario.csv``.
        lotes : ArquivoRecebido
            ``lotes.geojson``.
        referencia : ArquivoRecebido or None, optional
            CSV original preservado como evidencia (mesmas colunas, cruzado
            pela inscricao).

        Returns
        -------
        dict
            ``id`` da importacao, contadores e avisos.

        Raises
        ------
        ErroSinter
            Se algum arquivo nao puder ser lido.
        """
        try:
            colunas, linhas, avisos = ler_cadastro(cadastro.dados)
            por_geolot, avisos_geo = ler_geojson(lotes.dados, self.regras.crs_metrico)
        except ValueError as erro:
            raise ErroSinter(str(erro)) from erro
        avisos += avisos_geo

        referencias: dict[str, Referencia] = {}
        if referencia is not None:
            try:
                _, linhas_ref, avisos_ref = ler_cadastro(
                    referencia.dados, obrigatorias=("inscricao_imobiliaria",), exigir_tipo=False
                )
            except ValueError as erro:
                raise ErroSinter(f"Arquivo de referencia: {erro}") from erro
            avisos += [f"Referência: {a}" for a in avisos_ref]
            por_inscricao = {
                r.campos["inscricao_imobiliaria"]: r for r in linhas_ref if not r.duplicada
            }
            for linha in linhas:
                achada = por_inscricao.get(linha.campos.get("inscricao_imobiliaria", ""))
                if achada and not linha.duplicada:
                    referencias[linha.identificador] = Referencia(
                        referencia.nome, achada.linha, achada.campos
                    )

        geolots_csv = {linha.campos.get("geolot", "") for linha in linhas}
        sem_imovel = [g for g in por_geolot if g not in geolots_csv]
        if sem_imovel:
            avisos.append(f"{len(sem_imovel)} lote(s) do GeoJSON sem unidade no CSV")

        status: dict[str, str] = {}
        for linha in linhas:
            imovel = ImovelArmazenado(
                linha.identificador,
                linha.linha,
                colunas,
                linha.campos,
                linha.duplicada,
                por_geolot.get(linha.campos.get("geolot", "")),
            )
            status[linha.identificador] = self.avaliar(imovel).status

        importacao_id = uuid.uuid4().hex[:12]
        self.repositorio.salvar_importacao(
            NovaImportacao(
                id=importacao_id,
                arquivo_cadastro=cadastro.nome,
                arquivo_lotes=lotes.nome,
                arquivo_referencia=referencia.nome if referencia else None,
                versao_regras=self.regras.versao,
                municipio=self.regras.municipio,
                colunas=colunas,
                avisos=avisos,
                linhas=linhas,
                status=status,
                lotes=list(por_geolot.values()),
                referencias=referencias,
            )
        )
        contagem = Counter(status.values())
        return {
            "id": importacao_id,
            "imoveis": len(linhas),
            "lotes": len(por_geolot),
            "com_referencia": len(referencias),
            "status": {s: contagem.get(s, 0) for s in ROTULOS_STATUS},
            "avisos": avisos,
        }

    def listar(self, importacao_id: str) -> dict[str, object]:
        """Imoveis com status, pendencias e referencia ao mapa.

        Parameters
        ----------
        importacao_id : str
            Id da importacao.

        Returns
        -------
        dict
            ``importacao``, ``contadores``, ``extensao``, ``imoveis`` e
            ``mapa`` (FeatureCollection dos lotes com o status agregado).

        Raises
        ------
        NaoEncontrado
            Se a importacao nao existir.
        """
        importacao = self.repositorio.obter_importacao(importacao_id)
        if importacao is None:
            raise NaoEncontrado(f"Importação {importacao_id} não encontrada")
        imoveis = self.repositorio.listar_imoveis(importacao_id)
        lotes = self.repositorio.listar_lotes(importacao_id)

        serializados = []
        imoveis_por_geolot: dict[str, list[str]] = {}
        status_por_geolot: dict[str, list[str]] = {}
        cadastrais = mapa = avisos = 0
        nao_verificados: set[str] = set()
        for imovel in imoveis:
            avaliacao = self.avaliar(imovel)
            serializados.append(self.serializar(imovel, avaliacao))
            nao_verificados.update(avaliacao.nao_verificados)
            if imovel.lote:
                geolot = imovel.lote.geolot
                imoveis_por_geolot.setdefault(geolot, []).append(imovel.identificador)
                status_por_geolot.setdefault(geolot, []).append(avaliacao.status)
            for p in avaliacao.pendencias:
                if p.severidade == "aviso":
                    avisos += 1
                elif p.categoria == "mapa":
                    mapa += 1
                else:
                    cadastrais += 1

        features = []
        for lote in lotes:
            features.append(
                {
                    "type": "Feature",
                    "geometry": lote.geometria if lote.problema != "vazia" else None,
                    "properties": {
                        "geolot": lote.geolot,
                        "status": _pior_status(status_por_geolot.get(lote.geolot, [])),
                        "imoveis": imoveis_por_geolot.get(lote.geolot, []),
                        "valida": lote.valida,
                        "problema": lote.problema,
                        "area_m2": round(lote.area_m2, 2) if lote.area_m2 else None,
                    },
                }
            )

        contagem = Counter(i["status"] for i in serializados)
        return {
            "importacao": {
                **importacao,
                "regras": self.regras.versao,
                "nao_verificados": sorted(nao_verificados),
            },
            "contadores": {
                "imoveis": len(serializados),
                "lotes": len(lotes),
                "pendencias_cadastrais": cadastrais,
                "alertas_mapa": mapa,
                "avisos": avisos,
                **{f"status_{s}": contagem.get(s, 0) for s in ROTULOS_STATUS},
            },
            "extensao": extensao(lotes),
            "imoveis": serializados,
            "mapa": {"type": "FeatureCollection", "features": features},
        }

    def obter(self, importacao_id: str, identificador: str) -> tuple[ImovelArmazenado, Avaliacao]:
        """Imovel e sua avaliacao atual.

        Parameters
        ----------
        importacao_id, identificador : str
            Imovel buscado.

        Returns
        -------
        tuple (ImovelArmazenado, Avaliacao)
            Dados e validacao.

        Raises
        ------
        NaoEncontrado
            Se o imovel nao existir.
        """
        imovel = self.repositorio.obter_imovel(importacao_id, identificador)
        if imovel is None:
            raise NaoEncontrado(f"Imóvel {identificador} não encontrado na importação")
        return imovel, self.avaliar(imovel)

    def corrigir(
        self,
        importacao_id: str,
        identificador: str,
        campo: str,
        valor: str,
        fonte: str,
        observacao: str = "",
    ) -> dict[str, object]:
        """Registra a correcao confirmada pelo servidor e revalida o imovel.

        Parameters
        ----------
        importacao_id, identificador : str
            Imovel corrigido.
        campo : str
            Campo alterado (um dos ``regras.campos_editaveis``).
        valor : str
            Valor confirmado. Texto vazio limpa o campo.
        fonte : str
            Origem do valor (obrigatoria).
        observacao : str, optional
            Nota do servidor.

        Returns
        -------
        dict
            ``imovel`` revalidado, ``correcao``, ``resolvidas`` e ``novas``
            (ids das pendencias que sumiram e que surgiram).

        Raises
        ------
        ErroSinter
            Campo nao editavel, fonte vazia ou textos longos demais.
        NaoEncontrado
            Se o imovel nao existir.
        ConflitoCorrecao
            Se o campo mudou desde a leitura.
        """
        campo = campo.strip()
        valor = valor.strip()
        fonte = fonte.strip()
        if campo not in self.regras.campos_editaveis:
            editaveis = ", ".join(sorted(self.regras.campos_editaveis))
            raise ErroSinter(f"O campo {campo!r} não pode ser corrigido. Editáveis: {editaveis}")
        if not fonte:
            raise ErroSinter("Informe a fonte da correção")
        if len(valor) > MAX_VALOR or len(fonte) > MAX_FONTE or len(observacao) > MAX_OBSERVACAO:
            raise ErroSinter("Valor, fonte ou observação longos demais")

        imovel, antes = self.obter(importacao_id, identificador)
        esperado = imovel.campos.get(campo) if campo in imovel.colunas else None
        colunas = imovel.colunas if campo in imovel.colunas else [*imovel.colunas, campo]
        corrigido = ImovelArmazenado(
            imovel.identificador,
            imovel.linha,
            colunas,
            {**imovel.campos, campo: valor},
            imovel.duplicada,
            imovel.lote,
            imovel.referencia,
            imovel.correcoes,
        )
        depois = self.avaliar(corrigido)
        correcao = self.repositorio.registrar_correcao(
            importacao_id,
            identificador,
            campo,
            esperado,
            valor,
            fonte,
            observacao.strip(),
            antes.status,
            depois.status,
        )
        atualizado, avaliacao = self.obter(importacao_id, identificador)
        ids_antes = {p.id for p in antes.pendencias}
        ids_depois = {p.id for p in avaliacao.pendencias}
        return {
            "imovel": self.serializar(atualizado, avaliacao),
            "correcao": correcao.para_dict(),
            "resolvidas": sorted(ids_antes - ids_depois),
            "novas": sorted(ids_depois - ids_antes),
        }

    def serializar(self, imovel: ImovelArmazenado, avaliacao: Avaliacao) -> dict[str, object]:
        """Imovel no formato da API.

        Parameters
        ----------
        imovel : ImovelArmazenado
            Dados gravados.
        avaliacao : Avaliacao
            Validacao atual.

        Returns
        -------
        dict
            Identificacao, enquadramento, campos, status, pendencias, mapa,
            evidencia disponivel e historico.
        """
        primeira = next(
            (p for p in avaliacao.pendencias if p.severidade != "aviso"),
            avaliacao.pendencias[0] if avaliacao.pendencias else None,
        )
        return {
            "identificador": imovel.identificador,
            "inscricao_imobiliaria": imovel.campos.get("inscricao_imobiliaria", ""),
            "geolot": imovel.campos.get("geolot", ""),
            "linha": imovel.linha,
            "enquadramento": avaliacao.enquadramento.para_dict()
            if avaliacao.enquadramento
            else None,
            "campos": {c: imovel.campos.get(c, "") for c in imovel.colunas},
            "status": avaliacao.status,
            "status_rotulo": ROTULOS_STATUS[avaliacao.status],
            "resumo": primeira.mensagem if primeira else ROTULOS_STATUS["passou"],
            "pendencias": [p.para_dict() for p in avaliacao.pendencias],
            "nao_verificados": avaliacao.nao_verificados,
            "mapa": imovel.lote.mapa()
            if imovel.lote
            else {"geolot": imovel.campos.get("geolot", ""), "tem_geometria": False},
            "referencia": {
                "fonte": imovel.referencia.fonte,
                "linha": imovel.referencia.linha,
            }
            if imovel.referencia
            else None,
            "correcoes": [c.para_dict() for c in imovel.correcoes],
        }


def _pior_status(status: list[str]) -> str:
    """Escolhe o status mais grave entre os imoveis de um lote.

    Parameters
    ----------
    status : list of str
        Status dos imoveis do lote.

    Returns
    -------
    str
        ``pendente``, ``alerta``, ``passou`` ou ``sem_cadastro`` (lote sem imovel).
    """
    for candidato in ("pendente", "alerta", "passou"):
        if candidato in status:
            return candidato
    return "sem_cadastro"
