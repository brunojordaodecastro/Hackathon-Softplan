"""Gestao dos documentos enviados pelo frontend: salvar, ingerir, listar e remover.

Os arquivos ficam na pasta ``documentos/`` do projeto (ou em
``DOCUMENTOS_DIR``); o texto, os chunks e os vetores ficam no Neo4j. O
caminho do arquivo e a ligacao entre os dois.
"""

from __future__ import annotations

import logging
import os
import re
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from dotenv import load_dotenv

from backend.ingestao.leitores import EXTENSOES_SUPORTADAS, ErroLeitura
from backend.ingestao.pipeline import ResultadoIngestao
from dados.conexao import RAIZ_PROJETO
from dados.modelos import DocumentoArmazenado

log = logging.getLogger(__name__)

_RESERVADOS_WINDOWS = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)
_PROIBIDOS = re.compile(r"[^\w.\- ()]+")


class ErroDocumento(RuntimeError):
    """Base dos erros da gestao de documentos."""


class ArquivoInvalido(ErroDocumento):
    """Nome, formato ou conteudo do arquivo nao pode ser ingerido."""


class ArquivoGrande(ErroDocumento):
    """O arquivo passa do tamanho maximo."""


class LimiteDocumentos(ErroDocumento):
    """Ja existe o numero maximo de documentos."""


class DocumentoNaoEncontrado(ErroDocumento):
    """Nao existe documento com o ``id`` informado."""


class ServicoIndisponivel(ErroDocumento):
    """Embedding, tokenizador ou Neo4j falharam durante a ingestao."""


class Pipeline(Protocol):
    """Interface minima do pipeline de ingestao."""

    def ingerir_arquivo(self, caminho: str | Path, forcar: bool = False) -> ResultadoIngestao:
        """Ingere um arquivo."""
        ...


class Repositorio(Protocol):
    """Interface minima do repositorio de documentos."""

    def listar(self) -> list[DocumentoArmazenado]:
        """Todos os documentos."""
        ...

    def obter(self, documento_id: str) -> DocumentoArmazenado | None:
        """Um documento pelo ``id``."""
        ...

    def remover(self, documento_id: str | None = None, caminho: str | None = None) -> int:
        """Remove documentos e chunks."""
        ...


@dataclass(frozen=True)
class ConfigDocumentos:
    """Limites e pasta dos documentos enviados.

    Attributes
    ----------
    pasta : Path
        Onde os arquivos enviados sao guardados.
    max_documentos : int
        Quantidade maxima de documentos no banco (o frontend usa 10).
    max_bytes : int
        Tamanho maximo de cada arquivo.
    """

    pasta: Path = RAIZ_PROJETO / "documentos"
    max_documentos: int = 10
    max_bytes: int = 20 * 1024 * 1024

    @classmethod
    def do_ambiente(cls) -> ConfigDocumentos:
        """Monta a configuracao a partir das variaveis ``DOCUMENTOS_*``.

        Le `DOCUMENTOS_DIR`, `DOCUMENTOS_MAX` e `DOCUMENTOS_MAX_MB`.

        Returns
        -------
        ConfigDocumentos
            Configuracao preenchida (variaveis ausentes usam os padroes).

        Raises
        ------
        ValueError
            Se algum limite for menor que 1.
        """
        load_dotenv(RAIZ_PROJETO / ".env")
        p = cls()
        config = cls(
            pasta=Path(os.getenv("DOCUMENTOS_DIR") or p.pasta),
            max_documentos=int(os.getenv("DOCUMENTOS_MAX", p.max_documentos)),
            max_bytes=int(
                float(os.getenv("DOCUMENTOS_MAX_MB", p.max_bytes / 1024 / 1024)) * 1024 * 1024
            ),
        )
        if config.max_documentos < 1 or config.max_bytes < 1:
            raise ValueError("DOCUMENTOS_MAX e DOCUMENTOS_MAX_MB devem ser >= 1")
        return config


@dataclass(frozen=True)
class DocumentoResumo:
    """Documento como o frontend mostra na lista.

    Attributes
    ----------
    id : str
        ``id`` do documento no Neo4j.
    nome : str
        Nome do arquivo.
    tamanho_bytes : int or None
        Tamanho do arquivo, se ele ainda existir no disco.
    ingerido_em : str or None
        Data da ingestao em ISO 8601.
    n_chunks : int
        Chunks gravados.
    """

    id: str
    nome: str
    tamanho_bytes: int | None
    ingerido_em: str | None
    n_chunks: int


@dataclass(frozen=True)
class ResultadoEnvio:
    """Resultado de :meth:`GerenciadorDocumentos.enviar`.

    Attributes
    ----------
    documento : DocumentoResumo
        Documento gravado (ou o ja existente com o mesmo conteudo).
    novo : bool
        ``False`` quando o mesmo conteudo ja estava no banco.
    """

    documento: DocumentoResumo
    novo: bool


def nome_seguro(nome: str) -> str:
    """Limpa o nome de um arquivo enviado para guardar no disco.

    Remove pastas do nome (evita ``../``), troca caracteres fora de letras,
    numeros, espaco, ``.``, ``-``, ``_`` e parenteses por ``_``, tira pontos
    do inicio e limita o tamanho a 150 caracteres mantendo a extensao.

    Parameters
    ----------
    nome : str
        Nome enviado pelo navegador.

    Returns
    -------
    str
        Nome seguro, com a extensao em minusculas.

    Raises
    ------
    ArquivoInvalido
        Se a extensao nao for suportada ou o nome ficar vazio.
    """
    base = Path(nome.replace("\\", "/")).name.strip()
    base = _PROIBIDOS.sub("_", base).lstrip(". ")
    caminho = Path(base)
    extensao = caminho.suffix.lower()
    if extensao not in EXTENSOES_SUPORTADAS:
        aceitas = ", ".join(sorted(e.lstrip(".") for e in EXTENSOES_SUPORTADAS))
        raise ArquivoInvalido(
            f"Formato '{extensao or 'sem extensao'}' nao permitido. Use: {aceitas}."
        )
    radical = caminho.stem.strip()[: 150 - len(extensao)]
    if not radical:
        raise ArquivoInvalido("Nome de arquivo invalido.")
    if radical.upper() in _RESERVADOS_WINDOWS:
        radical = f"_{radical}"
    return f"{radical}{extensao}"


class GerenciadorDocumentos:
    """Recebe arquivos do frontend, ingere no Neo4j e mantem pasta e banco em acordo.

    As operacoes de escrita sao serializadas por uma trava: um envio por
    vez, porque a ingestao ocupa o servidor de embedding.

    Parameters
    ----------
    pipeline : Pipeline
        Normalmente um :class:`~backend.ingestao.pipeline.PipelineIngestao`.
    repositorio : Repositorio
        Normalmente um :class:`~dados.repositorio.RepositorioDocumentos`.
    config : ConfigDocumentos or None, optional
        Pasta e limites. ``None`` usa os padroes.
    """

    def __init__(
        self, pipeline: Pipeline, repositorio: Repositorio, config: ConfigDocumentos | None = None
    ) -> None:
        self._pipeline = pipeline
        self._repo = repositorio
        self.config = config or ConfigDocumentos()
        self.config.pasta.mkdir(parents=True, exist_ok=True)
        self._pasta = self.config.pasta.resolve()
        self._trava = threading.Lock()

    @property
    def max_bytes(self) -> int:
        """Tamanho maximo aceito por arquivo, em bytes."""
        return self.config.max_bytes

    def listar(self) -> list[DocumentoResumo]:
        """Lista os documentos do banco, com o tamanho do arquivo quando existir.

        Returns
        -------
        list of DocumentoResumo
            Do mais recente para o mais antigo.
        """
        return [self._resumo(d) for d in self._repo.listar()]

    def enviar(self, nome_arquivo: str, conteudo: bytes) -> ResultadoEnvio:
        """Guarda o arquivo na pasta de documentos e faz a ingestao no Neo4j.

        Enviar um arquivo com o mesmo nome substitui a versao anterior
        (arquivo e chunks). Se a ingestao falhar, a pasta volta ao estado
        anterior e nada muda no banco. Se o mesmo conteudo ja existir com
        outro nome, o arquivo novo e descartado e o existente e devolvido.

        Parameters
        ----------
        nome_arquivo : str
            Nome original do arquivo.
        conteudo : bytes
            Conteudo do arquivo.

        Returns
        -------
        ResultadoEnvio
            Documento gravado e se ele e novo.

        Raises
        ------
        ArquivoInvalido
            Extensao nao permitida, arquivo vazio, corrompido ou sem texto
            extraivel (por exemplo, PDF escaneado).
        ArquivoGrande
            Se passar de ``config.max_bytes``.
        LimiteDocumentos
            Se ja houver ``config.max_documentos`` e o nome for novo.
        ServicoIndisponivel
            Se o embedding, o tokenizador ou o Neo4j falharem.
        """
        nome = nome_seguro(nome_arquivo)
        if not conteudo:
            raise ArquivoInvalido("O arquivo esta vazio.")
        if len(conteudo) > self.config.max_bytes:
            limite_mb = self.config.max_bytes / 1024 / 1024
            raise ArquivoGrande(f"O arquivo passa do limite de {limite_mb:.0f} MB.")
        destino = self._pasta / nome
        caminho = destino.as_posix()

        with self._trava:
            existentes = self._repo.listar()
            substitui = any(d.caminho == caminho for d in existentes)
            if not substitui and len(existentes) >= self.config.max_documentos:
                raise LimiteDocumentos(
                    f"Limite de {self.config.max_documentos} documentos atingido; remova um antes."
                )
            reserva = self._guardar_reserva(destino)
            destino.write_bytes(conteudo)
            try:
                resultado = self._pipeline.ingerir_arquivo(destino)
            except (ErroLeitura, UnicodeDecodeError, ValueError) as erro:
                self._restaurar(destino, reserva)
                raise ArquivoInvalido(f"Nao foi possivel ler o arquivo: {erro}") from erro
            except Exception as erro:
                self._restaurar(destino, reserva)
                log.exception("Falha ao ingerir %s", nome)
                raise ServicoIndisponivel(
                    f"Falha na ingestao ({type(erro).__name__}): {erro}"
                ) from erro

            if resultado.status == "vazio":
                self._restaurar(destino, reserva)
                raise ArquivoInvalido(
                    "Nenhum texto foi extraido do arquivo (PDF escaneado ou documento vazio?)."
                )
            documento = self._repo.obter(resultado.documento_id or "")
            if documento is None:  # pragma: no cover - o pipeline acabou de gravar
                self._restaurar(destino, reserva)
                raise ServicoIndisponivel("O documento nao foi encontrado apos a ingestao.")
            if resultado.status == "ignorado" and documento.caminho != caminho:
                self._restaurar(destino, reserva)
            else:
                self._descartar(reserva)
            return ResultadoEnvio(self._resumo(documento), novo=resultado.status == "ingerido")

    def remover(self, documento_id: str) -> None:
        """Remove o documento do banco e o arquivo da pasta de documentos.

        Arquivos fora da pasta de documentos (ingeridos pela linha de
        comando) nao sao apagados do disco, so do banco.

        Parameters
        ----------
        documento_id : str
            ``id`` do documento.

        Returns
        -------
        None

        Raises
        ------
        DocumentoNaoEncontrado
            Se o documento nao existir.
        """
        with self._trava:
            documento = self._repo.obter(documento_id)
            if documento is None:
                raise DocumentoNaoEncontrado(f"Documento {documento_id} nao encontrado.")
            self._repo.remover(documento_id=documento_id)
            arquivo = Path(documento.caminho)
            if self._dentro_da_pasta(arquivo):
                arquivo.unlink(missing_ok=True)

    def _resumo(self, documento: DocumentoArmazenado) -> DocumentoResumo:
        """Converta os metadados do banco no formato da lista.

        Parameters
        ----------
        documento : DocumentoArmazenado
            Documento do banco.

        Returns
        -------
        DocumentoResumo
            Com o tamanho do arquivo, se ele existir.
        """
        arquivo = Path(documento.caminho)
        tamanho = arquivo.stat().st_size if arquivo.is_file() else None
        return DocumentoResumo(
            documento.id, documento.nome, tamanho, documento.ingerido_em, documento.n_chunks
        )

    def _dentro_da_pasta(self, arquivo: Path) -> bool:
        """Indica se um caminho fica dentro da pasta de documentos.

        Parameters
        ----------
        arquivo : Path
            Caminho a verificar.

        Returns
        -------
        bool
            ``True`` se ``arquivo`` estiver dentro de ``config.pasta``.
        """
        try:
            return arquivo.resolve().is_relative_to(self._pasta)
        except OSError:
            return False

    @staticmethod
    def _guardar_reserva(destino: Path) -> Path | None:
        """Renomeia o arquivo existente para poder voltar atras se a ingestao falhar.

        Parameters
        ----------
        destino : Path
            Arquivo que sera sobrescrito.

        Returns
        -------
        Path or None
            Caminho da copia de reserva, ou ``None`` se nao havia arquivo.
        """
        if not destino.exists():
            return None
        reserva = destino.with_name(destino.name + ".reserva")
        os.replace(destino, reserva)
        return reserva

    @staticmethod
    def _restaurar(destino: Path, reserva: Path | None) -> None:
        """Apaga o arquivo novo e devolve a versao anterior, se houver.

        Parameters
        ----------
        destino : Path
            Arquivo recem-gravado.
        reserva : Path or None
            Copia de reserva criada por :meth:`_guardar_reserva`.

        Returns
        -------
        None
        """
        destino.unlink(missing_ok=True)
        if reserva is not None:
            os.replace(reserva, destino)

    @staticmethod
    def _descartar(reserva: Path | None) -> None:
        """Apaga a copia de reserva depois de uma ingestao bem-sucedida.

        Parameters
        ----------
        reserva : Path or None
            Copia de reserva, ou ``None``.

        Returns
        -------
        None
        """
        if reserva is not None:
            reserva.unlink(missing_ok=True)
