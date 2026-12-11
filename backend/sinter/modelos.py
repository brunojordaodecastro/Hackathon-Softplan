"""Estruturas trocadas entre o servico do pre-validador e o repositorio."""

from __future__ import annotations

from dataclasses import dataclass, field

from backend.sinter.geo import LoteGeo
from backend.sinter.importacao import LinhaCadastro


@dataclass(frozen=True)
class Correcao:
    """Correcao confirmada pelo servidor.

    Attributes
    ----------
    id : str
        Identificador da correcao.
    campo : str
        Campo alterado.
    valor_anterior : str or None
        Valor antes da correcao; ``None`` se o campo nao existia no arquivo.
    valor_novo : str
        Valor confirmado.
    fonte : str
        Origem do valor (documento, ficha, arquivo de referencia).
    observacao : str
        Nota livre do servidor.
    status_antes : str
        Status do imovel antes da correcao.
    status_depois : str
        Status depois da revalidacao.
    criada_em : str
        Data e hora ISO 8601.
    """

    id: str
    campo: str
    valor_anterior: str | None
    valor_novo: str
    fonte: str
    observacao: str
    status_antes: str
    status_depois: str
    criada_em: str

    def para_dict(self) -> dict[str, object]:
        """Serializa para a API.

        Returns
        -------
        dict
            Todos os campos da correcao.
        """
        return {
            "id": self.id,
            "campo": self.campo,
            "valor_anterior": self.valor_anterior,
            "valor_novo": self.valor_novo,
            "fonte": self.fonte,
            "observacao": self.observacao,
            "status_antes": self.status_antes,
            "status_depois": self.status_depois,
            "criada_em": self.criada_em,
        }


@dataclass(frozen=True)
class Referencia:
    """Linha do arquivo de referencia (evidencia) ligada a um imovel.

    Attributes
    ----------
    fonte : str
        Nome do arquivo de referencia.
    linha : int
        Linha no arquivo de referencia.
    campos : dict of str to str
        Valores da linha.
    """

    fonte: str
    linha: int
    campos: dict[str, str]


@dataclass(frozen=True)
class ImovelArmazenado:
    """Imovel como esta gravado, com lote, evidencia e historico.

    Attributes
    ----------
    identificador : str
        Inscricao, ou ``linha-N``.
    linha : int
        Linha no CSV importado.
    colunas : list of str
        Colunas do imovel (as do CSV mais as acrescentadas por correcao).
    campos : dict of str to str
        Valores atuais, como texto.
    duplicada : bool
        Inscricao repetida no arquivo.
    lote : LoteGeo or None
        Lote vinculado pelo geolot.
    referencia : Referencia or None
        Evidencia do arquivo de referencia, se houver.
    correcoes : list of Correcao
        Historico, da mais antiga para a mais recente.
    """

    identificador: str
    linha: int
    colunas: list[str]
    campos: dict[str, str]
    duplicada: bool = False
    lote: LoteGeo | None = None
    referencia: Referencia | None = None
    correcoes: list[Correcao] = field(default_factory=list)


@dataclass(frozen=True)
class NovaImportacao:
    """Dados de uma importacao prontos para gravar.

    Attributes
    ----------
    id : str
        Identificador da importacao.
    arquivo_cadastro, arquivo_lotes : str
        Nomes dos arquivos recebidos.
    arquivo_referencia : str or None
        Nome do arquivo de referencia, se enviado.
    versao_regras : str
        Versao das regras usada.
    municipio : str
        Municipio do de-para.
    colunas : list of str
        Colunas do CSV.
    avisos : list of str
        Avisos de leitura dos arquivos.
    linhas : list of LinhaCadastro
        Unidades lidas.
    status : dict of str to str
        Status inicial por identificador.
    lotes : list of LoteGeo
        Lotes do GeoJSON.
    referencias : dict of str to Referencia
        Evidencia por identificador.
    """

    id: str
    arquivo_cadastro: str
    arquivo_lotes: str
    arquivo_referencia: str | None
    versao_regras: str
    municipio: str
    colunas: list[str]
    avisos: list[str]
    linhas: list[LinhaCadastro]
    status: dict[str, str]
    lotes: list[LoteGeo]
    referencias: dict[str, Referencia] = field(default_factory=dict)


class ConflitoCorrecao(RuntimeError):
    """O valor do campo mudou desde a leitura; a correcao nao foi gravada."""
