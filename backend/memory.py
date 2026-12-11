"""Memoria do modelo no Neo4j: vetores (HNSW) + texto (full-text/BM25) + busca hibrida."""
import os
import uuid
from datetime import datetime, timezone

from dotenv import load_dotenv
from neo4j import GraphDatabase

load_dotenv()

EMBEDDING_DIM = int(os.getenv("EMBEDDING_DIM", "384"))
RRF_K = 60


class Memory:
    def __init__(self, dim: int = EMBEDDING_DIM):
        self.dim = dim
        self.driver = GraphDatabase.driver(
            os.environ["NEO4J_URI"],
            auth=(os.environ["NEO4J_USER"], os.environ["NEO4J_PASSWORD"]),
        )

    def close(self):
        self.driver.close()

    def setup(self):
        """Cria constraint e indices (idempotente)."""
        with self.driver.session() as s:
            s.run(
                "CREATE CONSTRAINT memory_id IF NOT EXISTS "
                "FOR (m:Memory) REQUIRE m.id IS UNIQUE"
            )
            s.run(
                "CREATE VECTOR INDEX memory_vec IF NOT EXISTS "
                "FOR (m:Memory) ON (m.embedding) "
                "OPTIONS {indexConfig: {`vector.dimensions`: $dim, "
                "`vector.similarity_function`: 'cosine'}}",
                dim=self.dim,
            )
            s.run(
                "CREATE FULLTEXT INDEX memory_text IF NOT EXISTS "
                "FOR (m:Memory) ON EACH [m.text]"
            )
            s.run("CALL db.awaitIndexes(60)").consume()

    def add(self, text: str, embedding: list[float], session_id: str = "default",
            kind: str = "fact") -> str:
        if len(embedding) != self.dim:
            raise ValueError(f"embedding tem {len(embedding)} dims, esperado {self.dim}")
        mid = str(uuid.uuid4())
        with self.driver.session() as s:
            s.run(
                "CREATE (m:Memory {id: $id, text: $text, kind: $kind, "
                "session_id: $sid, created_at: $ts}) "
                "WITH m CALL db.create.setNodeVectorProperty(m, 'embedding', $emb) "
                "RETURN m.id",
                id=mid, text=text, kind=kind, sid=session_id,
                ts=datetime.now(timezone.utc).isoformat(), emb=embedding,
            ).consume()
        return mid

    def search_vector(self, embedding: list[float], k: int = 5):
        with self.driver.session() as s:
            res = s.run(
                "CALL db.index.vector.queryNodes('memory_vec', $k, $emb) "
                "YIELD node, score RETURN node.id AS id, node.text AS text, score",
                k=k, emb=embedding,
            )
            return [r.data() for r in res]

    def search_text(self, query: str, k: int = 5):
        with self.driver.session() as s:
            res = s.run(
                "CALL db.index.fulltext.queryNodes('memory_text', $q, {limit: $k}) "
                "YIELD node, score RETURN node.id AS id, node.text AS text, score",
                q=query, k=k,
            )
            return [r.data() for r in res]

    def search_hybrid(self, query: str, embedding: list[float], k: int = 5):
        """Combina vetor e BM25 com Reciprocal Rank Fusion."""
        fused: dict[str, dict] = {}
        for results in (self.search_vector(embedding, k * 2), self.search_text(query, k * 2)):
            for rank, r in enumerate(results, start=1):
                item = fused.setdefault(r["id"], {"id": r["id"], "text": r["text"], "rrf": 0.0})
                item["rrf"] += 1.0 / (RRF_K + rank)
        return sorted(fused.values(), key=lambda x: x["rrf"], reverse=True)[:k]

    def clear(self):
        with self.driver.session() as s:
            s.run("MATCH (m:Memory) DETACH DELETE m").consume()
