"""Persistencia de documentos e chunks no Neo4j."""

from __future__ import annotations

from collections.abc import Iterator, Sequence

from neo4j import Driver, ManagedTransaction

from dados.modelos import Chunk, Documento, DocumentoArmazenado

_RETORNO_DOCUMENTO = (
    "RETURN d.id AS id, d.caminho AS caminho, d.nome AS nome, d.n_chunks AS n_chunks, "
    "d.n_caracteres AS n_caracteres, toString(d.ingerido_em) AS ingerido_em"
)


def _para_armazenado(registro: object) -> DocumentoArmazenado:
    """Converta uma linha de ``_RETORNO_DOCUMENTO`` em :class:`DocumentoArmazenado`.

    Parameters
    ----------
    registro : neo4j.Record
        Linha com as colunas de ``_RETORNO_DOCUMENTO``.

    Returns
    -------
    DocumentoArmazenado
        Metadados do documento.
    """
    return DocumentoArmazenado(
        id=registro["id"],
        caminho=registro["caminho"],
        nome=registro["nome"],
        n_chunks=int(registro["n_chunks"] or 0),
        n_caracteres=int(registro["n_caracteres"] or 0),
        ingerido_em=registro["ingerido_em"],
    )


class RepositorioDocumentos:
    """Grava, consulta e remove documentos e seus chunks no Neo4j.

    Cada gravacao roda em uma unica transacao: ou o documento entra
    inteiro (documento, chunks, vetores e relacionamentos), ou nada muda.

    Parameters
    ----------
    driver : neo4j.Driver
        Driver conectado ao Neo4j. O repositorio nao fecha o driver.
    database : str or None, optional
        Banco de destino. ``None`` usa o banco padrao.
    tamanho_lote : int, optional
        Quantidade de chunks enviados por comando ``UNWIND``. Lotes menores
        reduzem o tamanho de cada requisicao (cada vetor de 4096 floats
        ocupa cerca de 32 KB).
    """

    def __init__(self, driver: Driver, database: str | None = None, tamanho_lote: int = 50) -> None:
        if tamanho_lote < 1:
            raise ValueError("tamanho_lote deve ser >= 1")
        self._driver = driver
        self._database = database
        self._tamanho_lote = tamanho_lote

    def documento_existe(self, documento_id: str) -> bool:
        """Verifica se um documento com esse conteudo ja foi ingerido.

        Parameters
        ----------
        documento_id : str
            Hash SHA-256 do conteudo do documento.

        Returns
        -------
        bool
            ``True`` se existir um ``:Documento`` com esse ``id``.
        """
        registros = self._driver.execute_query(
            "MATCH (d:Documento {id: $id}) RETURN count(d) > 0 AS existe",
            parameters_={"id": documento_id},
            database_=self._database,
        ).records
        return bool(registros[0]["existe"])

    def salvar(self, documento: Documento, chunks: Sequence[Chunk]) -> int:
        """Grava um documento e seus chunks, substituindo a versao anterior.

        Antes de gravar, remove qualquer documento com o mesmo ``caminho``
        ou o mesmo ``id`` (e os chunks dele). Assim, reingerir um arquivo
        alterado nao deixa chunks antigos no banco. Os chunks ficam ligados
        ao documento por ``TEM_CHUNK`` e entre si, em ordem, por ``PROXIMO``.

        Parameters
        ----------
        documento : Documento
            Documento de origem.
        chunks : Sequence of Chunk
            Chunks do documento, com ``embedding`` preenchido.

        Returns
        -------
        int
            Quantidade de chunks gravados.

        Raises
        ------
        ValueError
            Se algum chunk pertencer a outro documento.
        """
        outros = [c.id for c in chunks if c.documento_id != documento.id]
        if outros:
            raise ValueError(f"Chunks de outro documento: {outros[:3]}")
        with self._driver.session(database=self._database) as sessao:
            return sessao.execute_write(
                self._salvar_tx, documento, list(chunks), self._tamanho_lote
            )

    def remover(self, documento_id: str | None = None, caminho: str | None = None) -> int:
        """Remove documentos (e seus chunks) por ``id`` e/ou ``caminho``.

        Parameters
        ----------
        documento_id : str or None, optional
            ``id`` do documento a remover.
        caminho : str or None, optional
            Caminho do arquivo de origem a remover.

        Returns
        -------
        int
            Quantidade de documentos removidos.

        Raises
        ------
        ValueError
            Se nenhum criterio for informado.
        """
        if documento_id is None and caminho is None:
            raise ValueError("Informe documento_id ou caminho")
        with self._driver.session(database=self._database) as sessao:
            return sessao.execute_write(self._remover_tx, documento_id, caminho)

    def contar_chunks(self, documento_id: str) -> int:
        """Conta os chunks ligados a um documento.

        Parameters
        ----------
        documento_id : str
            ``id`` do documento.

        Returns
        -------
        int
            Quantidade de chunks ligados por ``TEM_CHUNK``.
        """
        registros = self._driver.execute_query(
            "MATCH (:Documento {id: $id})-[:TEM_CHUNK]->(c:Chunk) RETURN count(c) AS n",
            parameters_={"id": documento_id},
            database_=self._database,
        ).records
        return int(registros[0]["n"])

    def listar(self) -> list[DocumentoArmazenado]:
        """Lista todos os documentos gravados.

        Returns
        -------
        list of DocumentoArmazenado
            Documentos do mais recente para o mais antigo.
        """
        registros = self._driver.execute_query(
            "MATCH (d:Documento) " + _RETORNO_DOCUMENTO + " ORDER BY d.ingerido_em DESC, d.nome",
            database_=self._database,
        ).records
        return [_para_armazenado(r) for r in registros]

    def obter(self, documento_id: str) -> DocumentoArmazenado | None:
        """Busca um documento pelo ``id``.

        Parameters
        ----------
        documento_id : str
            ``id`` do documento.

        Returns
        -------
        DocumentoArmazenado or None
            O documento, ou ``None`` se nao existir.
        """
        registros = self._driver.execute_query(
            "MATCH (d:Documento {id: $id}) " + _RETORNO_DOCUMENTO,
            parameters_={"id": documento_id},
            database_=self._database,
        ).records
        return _para_armazenado(registros[0]) if registros else None

    @staticmethod
    def _remover_tx(tx: ManagedTransaction, documento_id: str | None, caminho: str | None) -> int:
        """Apaga documentos que casam com ``id`` ou ``caminho`` dentro de uma transacao.

        Parameters
        ----------
        tx : neo4j.ManagedTransaction
            Transacao de escrita aberta.
        documento_id : str or None
            ``id`` do documento.
        caminho : str or None
            Caminho do arquivo de origem.

        Returns
        -------
        int
            Quantidade de documentos apagados.
        """
        parametros = {"id": documento_id, "caminho": caminho}
        filtro = "MATCH (d:Documento) WHERE d.id = $id OR d.caminho = $caminho "
        tx.run(filtro + "MATCH (d)-[:TEM_CHUNK]->(c:Chunk) DETACH DELETE c", parametros).consume()
        registro = tx.run(filtro + "DETACH DELETE d RETURN count(*) AS n", parametros).single()
        return int(registro["n"]) if registro else 0

    @classmethod
    def _salvar_tx(
        cls,
        tx: ManagedTransaction,
        documento: Documento,
        chunks: list[Chunk],
        tamanho_lote: int,
    ) -> int:
        """Executa a gravacao completa do documento dentro de uma transacao.

        Parameters
        ----------
        tx : neo4j.ManagedTransaction
            Transacao de escrita aberta.
        documento : Documento
            Documento de origem.
        chunks : list of Chunk
            Chunks com ``embedding`` preenchido.
        tamanho_lote : int
            Chunks por comando ``UNWIND``.

        Returns
        -------
        int
            Quantidade de chunks gravados.
        """
        cls._remover_tx(tx, documento.id, documento.caminho)
        tx.run(
            "CREATE (:Documento {id: $id, caminho: $caminho, nome: $nome, "
            "n_caracteres: $n_caracteres, n_chunks: $n_chunks, ingerido_em: datetime()})",
            id=documento.id,
            caminho=documento.caminho,
            nome=documento.nome,
            n_caracteres=len(documento.texto),
            n_chunks=len(chunks),
        ).consume()

        gravados = 0
        for lote in _em_lotes(chunks, tamanho_lote):
            linhas = [
                {
                    "id": c.id,
                    "indice": c.indice,
                    "texto": c.texto,
                    "n_tokens": c.n_tokens,
                    "embedding": c.embedding,
                }
                for c in lote
            ]
            registro = tx.run(
                "MATCH (d:Documento {id: $documento_id}) "
                "UNWIND $linhas AS l "
                "CREATE (d)-[:TEM_CHUNK]->(c:Chunk {id: l.id, documento_id: $documento_id, "
                "indice: l.indice, texto: l.texto, n_tokens: l.n_tokens}) "
                "WITH c, l CALL db.create.setNodeVectorProperty(c, 'embedding', l.embedding) "
                "RETURN count(*) AS n",
                documento_id=documento.id,
                linhas=linhas,
            ).single()
            gravados += int(registro["n"]) if registro else 0

        tx.run(
            "MATCH (:Documento {id: $id})-[:TEM_CHUNK]->(c:Chunk) "
            "WITH c ORDER BY c.indice "
            "WITH collect(c) AS cs "
            "UNWIND range(0, size(cs) - 2) AS i "
            "WITH cs[i] AS atual, cs[i + 1] AS seguinte "
            "CREATE (atual)-[:PROXIMO]->(seguinte)",
            id=documento.id,
        ).consume()
        return gravados


def _em_lotes(itens: Sequence[Chunk], tamanho: int) -> Iterator[Sequence[Chunk]]:
    """Divide uma sequencia em fatias consecutivas.

    Parameters
    ----------
    itens : Sequence of Chunk
        Itens a dividir.
    tamanho : int
        Tamanho maximo de cada fatia.

    Returns
    -------
    Iterator of Sequence of Chunk
        Fatias em ordem; a ultima pode ser menor.
    """
    for inicio in range(0, len(itens), tamanho):
        yield itens[inicio : inicio + tamanho]
