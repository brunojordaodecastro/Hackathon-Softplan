"""Persistencia do pre-validador no Neo4j, isolada do grafo de documentos do RAG.

Modelo do grafo (rotulos proprios, sem relacao com ``:Documento``/``:Chunk``)::

    (:Importacao {id, criada_em, arquivo_cadastro, arquivo_lotes, arquivo_referencia,
                  versao_regras, municipio, colunas, avisos, n_imoveis, n_lotes})
      -[:TEM_LOTE]-> (:Lote {chave, importacao_id, geolot, geojson, tipo_geometria,
                             valida, problema, detalhe, bbox, centro: point, area_m2,
                             propriedades_json})
      -[:CONTEM]->   (:Imovel {chave, importacao_id, id_imovel, linha, colunas, status,
                               inscricao_duplicada, <colunas do CSV como texto>})
                       -[:NO_LOTE]->        (:Lote)
                       -[:TEM_REFERENCIA]-> (:Referencia {fonte, linha, campos_json})
                       -[:TEM_CORRECAO]->   (:Correcao {id, campo, valor_anterior, valor_novo,
                                                        fonte, observacao, status_antes,
                                                        status_depois, criada_em})

``Lote.centro`` tem indice espacial (``POINT INDEX lote_centro``), usado
para achar lotes vizinhos.
"""

from __future__ import annotations

import json
import uuid

from neo4j import Driver, ManagedTransaction

from backend.sinter.geo import LoteGeo
from backend.sinter.modelos import (
    ConflitoCorrecao,
    Correcao,
    ImovelArmazenado,
    NovaImportacao,
    Referencia,
)

_ESQUEMA = (
    "CREATE CONSTRAINT sinter_importacao_id IF NOT EXISTS "
    "FOR (i:Importacao) REQUIRE i.id IS UNIQUE",
    "CREATE CONSTRAINT sinter_imovel_chave IF NOT EXISTS FOR (m:Imovel) REQUIRE m.chave IS UNIQUE",
    "CREATE CONSTRAINT sinter_lote_chave IF NOT EXISTS FOR (l:Lote) REQUIRE l.chave IS UNIQUE",
    "CREATE CONSTRAINT sinter_correcao_id IF NOT EXISTS FOR (c:Correcao) REQUIRE c.id IS UNIQUE",
    "CREATE INDEX sinter_imovel_inscricao IF NOT EXISTS "
    "FOR (m:Imovel) ON (m.inscricao_imobiliaria)",
    "CREATE INDEX sinter_lote_geolot IF NOT EXISTS FOR (l:Lote) ON (l.geolot)",
    "CREATE POINT INDEX lote_centro IF NOT EXISTS FOR (l:Lote) ON (l.centro)",
)

_LER_IMOVEIS = """
MATCH (:Importacao {id: $id})-[:CONTEM]->(m:Imovel)
WHERE $identificador IS NULL OR m.id_imovel = $identificador
OPTIONAL MATCH (m)-[:NO_LOTE]->(l:Lote)
OPTIONAL MATCH (m)-[:TEM_REFERENCIA]->(r:Referencia)
OPTIONAL MATCH (m)-[:TEM_CORRECAO]->(c:Correcao)
WITH m, l, r, c ORDER BY c.criada_em
WITH m, l, r, collect(c {.*, criada_em: toString(c.criada_em)}) AS correcoes
RETURN properties(m) AS imovel,
       CASE WHEN l IS NULL THEN null
            ELSE l {.*, centro: CASE WHEN l.centro IS NULL THEN null
                                     ELSE [l.centro.x, l.centro.y] END} END AS lote,
       properties(r) AS referencia, correcoes
ORDER BY m.linha
"""


class RepositorioSinter:
    """Grava e consulta importacoes, imoveis, lotes e correcoes no Neo4j.

    Parameters
    ----------
    driver : neo4j.Driver
        Driver conectado. O repositorio nao fecha o driver.
    database : str or None, optional
        Banco de destino. ``None`` usa o padrao.
    """

    def __init__(self, driver: Driver, database: str | None = None) -> None:
        self._driver = driver
        self._database = database

    def criar_esquema(self, timeout_s: int = 120) -> None:
        """Cria constraints e indices (idempotente).

        Parameters
        ----------
        timeout_s : int, optional
            Espera maxima para os indices ficarem online.

        Returns
        -------
        None
        """
        for comando in _ESQUEMA:
            self._driver.execute_query(comando, database_=self._database)
        self._driver.execute_query(
            "CALL db.awaitIndexes($t)", parameters_={"t": timeout_s}, database_=self._database
        )

    def salvar_importacao(self, importacao: NovaImportacao) -> None:
        """Grava a importacao inteira em uma transacao.

        Parameters
        ----------
        importacao : NovaImportacao
            Imoveis, lotes e evidencias.

        Returns
        -------
        None
        """
        with self._driver.session(database=self._database) as sessao:
            sessao.execute_write(_salvar_tx, importacao)

    def obter_importacao(self, importacao_id: str) -> dict[str, object] | None:
        """Metadados de uma importacao.

        Parameters
        ----------
        importacao_id : str
            Id da importacao.

        Returns
        -------
        dict or None
            Propriedades do no ``:Importacao``, ou ``None`` se nao existir.
        """
        registros = self._driver.execute_query(
            "MATCH (i:Importacao {id: $id}) RETURN i {.*, criada_em: toString(i.criada_em)} AS i",
            parameters_={"id": importacao_id},
            database_=self._database,
        ).records
        return dict(registros[0]["i"]) if registros else None

    def listar_imoveis(self, importacao_id: str) -> list[ImovelArmazenado]:
        """Imoveis da importacao com lote, evidencia e historico.

        Parameters
        ----------
        importacao_id : str
            Id da importacao.

        Returns
        -------
        list of ImovelArmazenado
            Na ordem do CSV.
        """
        return self._ler_imoveis(importacao_id, None)

    def obter_imovel(self, importacao_id: str, identificador: str) -> ImovelArmazenado | None:
        """Um imovel da importacao.

        Parameters
        ----------
        importacao_id : str
            Id da importacao.
        identificador : str
            Inscricao ou ``linha-N``.

        Returns
        -------
        ImovelArmazenado or None
            O imovel, ou ``None`` se nao existir.
        """
        imoveis = self._ler_imoveis(importacao_id, identificador)
        return imoveis[0] if imoveis else None

    def listar_lotes(self, importacao_id: str) -> list[LoteGeo]:
        """Todos os lotes da importacao, inclusive os sem imovel.

        Parameters
        ----------
        importacao_id : str
            Id da importacao.

        Returns
        -------
        list of LoteGeo
            Lotes ordenados por geolot.
        """
        registros = self._driver.execute_query(
            "MATCH (:Importacao {id: $id})-[:TEM_LOTE]->(l:Lote) "
            "RETURN l {.*, centro: CASE WHEN l.centro IS NULL THEN null "
            "ELSE [l.centro.x, l.centro.y] END} AS lote ORDER BY l.geolot",
            parameters_={"id": importacao_id},
            database_=self._database,
        ).records
        return [_para_lote(r["lote"]) for r in registros]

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
        """Altera o campo e grava a correcao, se o valor atual ainda for o esperado.

        Parameters
        ----------
        importacao_id, identificador : str
            Imovel corrigido.
        campo : str
            Campo alterado.
        valor_esperado : str or None
            Valor lido antes da revalidacao (controle de concorrencia).
        valor_novo : str
            Valor confirmado.
        fonte, observacao : str
            Origem do valor e nota.
        status_antes, status_depois : str
            Status antes e depois da revalidacao.

        Returns
        -------
        Correcao
            Correcao gravada.

        Raises
        ------
        ConflitoCorrecao
            Se o imovel nao existir ou o campo tiver mudado desde a leitura.
        """
        with self._driver.session(database=self._database) as sessao:
            return sessao.execute_write(
                _corrigir_tx,
                f"{importacao_id}|{identificador}",
                {
                    "id": str(uuid.uuid4()),
                    "campo": campo,
                    "esperado": valor_esperado,
                    "valor_novo": valor_novo,
                    "fonte": fonte,
                    "observacao": observacao,
                    "status_antes": status_antes,
                    "status_depois": status_depois,
                },
            )

    def vizinhos(
        self, importacao_id: str, identificador: str, raio_m: float = 200.0, limite: int = 5
    ) -> list[dict[str, object]]:
        """Lotes proximos ao lote do imovel, pelo indice espacial.

        Parameters
        ----------
        importacao_id, identificador : str
            Imovel de referencia.
        raio_m : float, optional
            Distancia maxima entre os centros, em metros.
        limite : int, optional
            Maximo de lotes.

        Returns
        -------
        list of dict
            ``{geolot, distancia_m, imoveis}``, do mais proximo ao mais distante.
        """
        registros = self._driver.execute_query(
            "MATCH (m:Imovel {chave: $chave})-[:NO_LOTE]->(l:Lote) WHERE l.centro IS NOT NULL "
            "MATCH (o:Lote) WHERE o.importacao_id = $id AND o <> l "
            "AND point.distance(o.centro, l.centro) <= $raio "
            "OPTIONAL MATCH (v:Imovel)-[:NO_LOTE]->(o) "
            "RETURN o.geolot AS geolot, round(point.distance(o.centro, l.centro)) AS distancia_m, "
            "collect(v.id_imovel) AS imoveis ORDER BY distancia_m LIMIT $limite",
            parameters_={
                "chave": f"{importacao_id}|{identificador}",
                "id": importacao_id,
                "raio": float(raio_m),
                "limite": int(limite),
            },
            database_=self._database,
        ).records
        return [
            {"geolot": r["geolot"], "distancia_m": r["distancia_m"], "imoveis": list(r["imoveis"])}
            for r in registros
        ]

    def remover_importacao(self, importacao_id: str) -> int:
        """Apaga uma importacao e tudo ligado a ela.

        Parameters
        ----------
        importacao_id : str
            Id da importacao.

        Returns
        -------
        int
            Nos apagados.
        """
        registro = self._driver.execute_query(
            "MATCH (n) WHERE (n:Importacao AND n.id = $id) "
            "OR ((n:Imovel OR n:Lote OR n:Referencia) AND n.importacao_id = $id) "
            "OPTIONAL MATCH (n)-[:TEM_CORRECAO]->(c:Correcao) "
            "WITH collect(DISTINCT n) + collect(DISTINCT c) AS nos "
            "UNWIND nos AS x DETACH DELETE x RETURN count(*) AS n",
            parameters_={"id": importacao_id},
            database_=self._database,
        ).records
        return int(registro[0]["n"]) if registro else 0

    def _ler_imoveis(self, importacao_id: str, identificador: str | None) -> list[ImovelArmazenado]:
        """Le os imoveis da importacao (todos ou um).

        Parameters
        ----------
        importacao_id : str
            Id da importacao.
        identificador : str or None
            Imovel buscado; ``None`` le todos.

        Returns
        -------
        list of ImovelArmazenado
            Na ordem do CSV.
        """
        registros = self._driver.execute_query(
            _LER_IMOVEIS,
            parameters_={"id": importacao_id, "identificador": identificador},
            database_=self._database,
        ).records
        return [
            _para_imovel(r["imovel"], r["lote"], r["referencia"], r["correcoes"]) for r in registros
        ]


def _salvar_tx(tx: ManagedTransaction, imp: NovaImportacao) -> None:
    """Cria importacao, lotes, imoveis, vinculos e evidencias.

    Parameters
    ----------
    tx : neo4j.ManagedTransaction
        Transacao de escrita.
    imp : NovaImportacao
        Dados a gravar.

    Returns
    -------
    None
    """
    tx.run(
        "CREATE (:Importacao {id: $id, criada_em: datetime(), arquivo_cadastro: $cadastro, "
        "arquivo_lotes: $lotes, arquivo_referencia: $referencia, versao_regras: $versao, "
        "municipio: $municipio, colunas: $colunas, avisos: $avisos, n_imoveis: $n_imoveis, "
        "n_lotes: $n_lotes})",
        id=imp.id,
        cadastro=imp.arquivo_cadastro,
        lotes=imp.arquivo_lotes,
        referencia=imp.arquivo_referencia,
        versao=imp.versao_regras,
        municipio=imp.municipio,
        colunas=imp.colunas,
        avisos=imp.avisos,
        n_imoveis=len(imp.linhas),
        n_lotes=len(imp.lotes),
    ).consume()
    tx.run(
        "MATCH (i:Importacao {id: $id}) UNWIND $lotes AS l "
        "CREATE (i)-[:TEM_LOTE]->(:Lote {chave: $id + '|' + l.geolot, importacao_id: $id, "
        "geolot: l.geolot, geojson: l.geojson, tipo_geometria: l.tipo, valida: l.valida, "
        "problema: l.problema, detalhe: l.detalhe, bbox: l.bbox, area_m2: l.area_m2, "
        "propriedades_json: l.propriedades, "
        "centro: CASE WHEN l.lon IS NULL THEN null "
        "ELSE point({longitude: l.lon, latitude: l.lat}) END})",
        id=imp.id,
        lotes=[_lote_para_grafo(lote) for lote in imp.lotes],
    ).consume()
    tx.run(
        "MATCH (i:Importacao {id: $id}) UNWIND $imoveis AS m "
        "CREATE (i)-[:CONTEM]->(n:Imovel {chave: $id + '|' + m.identificador, importacao_id: $id, "
        "id_imovel: m.identificador, linha: m.linha, colunas: $colunas, status: m.status, "
        "inscricao_duplicada: m.duplicada}) "
        "SET n += m.campos "
        "WITH n, m OPTIONAL MATCH (l:Lote {chave: $id + '|' + m.geolot}) "
        "FOREACH (_ IN CASE WHEN l IS NULL THEN [] ELSE [1] END | CREATE (n)-[:NO_LOTE]->(l))",
        id=imp.id,
        colunas=imp.colunas,
        imoveis=[
            {
                "identificador": linha.identificador,
                "linha": linha.linha,
                "status": imp.status.get(linha.identificador, "pendente"),
                "duplicada": linha.duplicada,
                "campos": linha.campos,
                "geolot": linha.campos.get("geolot", ""),
            }
            for linha in imp.linhas
        ],
    ).consume()
    if imp.referencias:
        tx.run(
            "UNWIND $refs AS r MATCH (n:Imovel {chave: $id + '|' + r.identificador}) "
            "CREATE (n)-[:TEM_REFERENCIA]->(:Referencia {importacao_id: $id, "
            "identificador: r.identificador, fonte: r.fonte, linha: r.linha, "
            "campos_json: r.campos_json})",
            id=imp.id,
            refs=[
                {
                    "identificador": ident,
                    "fonte": ref.fonte,
                    "linha": ref.linha,
                    "campos_json": json.dumps(ref.campos, ensure_ascii=False),
                }
                for ident, ref in imp.referencias.items()
            ],
        ).consume()


def _corrigir_tx(tx: ManagedTransaction, chave: str, p: dict[str, object]) -> Correcao:
    """Aplica a correcao se o valor atual for o esperado.

    Parameters
    ----------
    tx : neo4j.ManagedTransaction
        Transacao de escrita.
    chave : str
        ``importacao_id|identificador`` do imovel.
    p : dict
        Campo, valores, fonte, observacao, status e id da correcao.

    Returns
    -------
    Correcao
        Correcao gravada.

    Raises
    ------
    ConflitoCorrecao
        Se o imovel nao existir ou o valor atual nao for o esperado.
    """
    registro = tx.run(
        "MATCH (m:Imovel {chave: $chave}) "
        "WITH m, properties(m)[$campo] AS atual "
        "WHERE (atual IS NULL AND $esperado IS NULL) OR atual = $esperado "
        "SET m += $mapa, m.status = $status_depois, "
        "m.colunas = CASE WHEN $campo IN m.colunas THEN m.colunas ELSE m.colunas + $campo END "
        "CREATE (m)-[:TEM_CORRECAO]->(c:Correcao {id: $id, campo: $campo, "
        "valor_anterior: $esperado, valor_novo: $valor_novo, fonte: $fonte, "
        "observacao: $observacao, status_antes: $status_antes, status_depois: $status_depois, "
        "criada_em: datetime()}) "
        "RETURN c {.*, criada_em: toString(c.criada_em)} AS c",
        chave=chave,
        mapa={str(p["campo"]): p["valor_novo"]},
        **p,
    ).single()
    if registro is None:
        raise ConflitoCorrecao(
            f"O campo {p['campo']} mudou desde a leitura ou o imovel nao existe; recarregue."
        )
    return _para_correcao(registro["c"])


def _lote_para_grafo(lote: LoteGeo) -> dict[str, object]:
    """Monta as propriedades do no ``:Lote``.

    Parameters
    ----------
    lote : LoteGeo
        Lote analisado.

    Returns
    -------
    dict
        Propriedades; a geometria vai como texto GeoJSON e o centro como lon/lat.
    """
    return {
        "geolot": lote.geolot,
        "geojson": json.dumps(lote.geometria) if lote.geometria is not None else None,
        "tipo": lote.tipo,
        "valida": lote.valida,
        "problema": lote.problema,
        "detalhe": lote.detalhe,
        "bbox": list(lote.bbox) if lote.bbox else None,
        "area_m2": lote.area_m2,
        "propriedades": json.dumps(lote.propriedades, ensure_ascii=False),
        "lon": lote.centro[0] if lote.centro else None,
        "lat": lote.centro[1] if lote.centro else None,
    }


def _para_lote(dados: dict) -> LoteGeo:
    """Reconstroi o :class:`LoteGeo` a partir do no.

    Parameters
    ----------
    dados : dict
        Propriedades do ``:Lote`` (``centro`` como ``[lon, lat]``).

    Returns
    -------
    LoteGeo
        Lote.
    """
    bbox = dados.get("bbox")
    centro = dados.get("centro")
    return LoteGeo(
        geolot=dados["geolot"],
        geometria=json.loads(dados["geojson"]) if dados.get("geojson") else None,
        tipo=dados.get("tipo_geometria"),
        valida=bool(dados.get("valida")),
        problema=dados.get("problema"),
        detalhe=dados.get("detalhe") or "",
        bbox=(float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3])) if bbox else None,
        centro=(float(centro[0]), float(centro[1])) if centro else None,
        area_m2=dados.get("area_m2"),
        propriedades=json.loads(dados.get("propriedades_json") or "{}"),
    )


def _para_correcao(dados: dict) -> Correcao:
    """Converta o no ``:Correcao``.

    Parameters
    ----------
    dados : dict
        Propriedades do no, com ``criada_em`` como texto.

    Returns
    -------
    Correcao
        Correcao.
    """
    return Correcao(
        id=dados["id"],
        campo=dados["campo"],
        valor_anterior=dados.get("valor_anterior"),
        valor_novo=dados["valor_novo"],
        fonte=dados["fonte"],
        observacao=dados.get("observacao") or "",
        status_antes=dados["status_antes"],
        status_depois=dados["status_depois"],
        criada_em=dados["criada_em"],
    )


_PROPRIEDADES_INTERNAS = frozenset(
    {"chave", "importacao_id", "id_imovel", "linha", "colunas", "status", "inscricao_duplicada"}
)


def _para_imovel(
    dados: dict, lote: dict | None, referencia: dict | None, correcoes: list
) -> ImovelArmazenado:
    """Converta o no ``:Imovel`` e os nos ligados a ele.

    Parameters
    ----------
    dados : dict
        Propriedades do ``:Imovel``.
    lote : dict or None
        Propriedades do ``:Lote`` vinculado.
    referencia : dict or None
        Propriedades da ``:Referencia``.
    correcoes : list
        Propriedades das ``:Correcao``, da mais antiga a mais recente.

    Returns
    -------
    ImovelArmazenado
        Imovel com lote, evidencia e historico.
    """
    colunas = list(dados.get("colunas") or [])
    campos = {
        k: str(v) for k, v in dados.items() if k not in _PROPRIEDADES_INTERNAS and k in colunas
    }
    ref = None
    if referencia:
        ref = Referencia(
            fonte=referencia["fonte"],
            linha=int(referencia["linha"]),
            campos=json.loads(referencia["campos_json"]),
        )
    return ImovelArmazenado(
        identificador=dados["id_imovel"],
        linha=int(dados["linha"]),
        colunas=colunas,
        campos=campos,
        duplicada=bool(dados.get("inscricao_duplicada")),
        lote=_para_lote(lote) if lote else None,
        referencia=ref,
        correcoes=[_para_correcao(c) for c in correcoes],
    )
