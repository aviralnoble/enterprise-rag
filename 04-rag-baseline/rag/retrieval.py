"""Read the approved C05 collections and merge comparable cosine distances."""

import hashlib
import json
import sqlite3
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
C05 = ROOT / "03-ingestion"
COLLECTIONS = {"c05_ds1_512": 20, "c05_ds2_512": 30, "c05_ds3_512": 57}
TOP_K = 5


@dataclass(frozen=True)
class Chunk:
    id: str
    source: str
    start: int
    end: int
    text: str


def verified_sources():
    data = C05 / "data"
    manifest = json.loads((data / "manifest.json").read_text(encoding="utf-8"))
    sources = {}
    for row in manifest["documents"]:
        # C05 offsets refer to the canonical LF fixtures regardless of checkout EOL.
        text = (data / row["path"]).read_text(encoding="utf-8")
        if hashlib.sha256(text.encode()).hexdigest() != row["source_sha256"]:
            raise ValueError("C05 synthetic fixture hash mismatch")
        sources[row["document_id"]] = text
    return sources


def store_file(path):
    db = path / "chroma.sqlite3"
    if not db.is_file():
        raise ValueError("C05 persisted Chroma database is missing")
    return db


def verify_collections(path):
    from contextlib import closing

    db = store_file(path)
    with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)) as connection:
        rows = connection.execute("select name, dimension from collections").fetchall()
    if any((name, 768) not in rows for name in COLLECTIONS):
        raise ValueError("Expected C05 collection or embedding dimension is missing")


class Retrieval:
    def __init__(self, path, sources, encoder=None):
        from chromadb import PersistentClient
        from chromadb.config import Settings

        verify_collections(path)
        client = PersistentClient(path=str(path), settings=Settings(
            anonymized_telemetry=False, migrations="validate"))
        self.collections = [client.get_collection(name, embedding_function=None)
                            for name in COLLECTIONS]
        self.chunks = {}
        for collection in self.collections:
            if (collection.count() != COLLECTIONS[collection.name]
                    or collection.configuration["hnsw"]["space"] != "cosine"):
                raise ValueError("Unexpected C05 collection configuration")
            records = collection.get(include=["documents", "metadatas"])
            for chunk_id, content, metadata in zip(records["ids"], records["documents"],
                                                   records["metadatas"], strict=True):
                source = metadata["document_id"]
                start, end = metadata["start_char"], metadata["end_char"]
                if (source not in sources or not 0 <= start < end <= len(sources[source])
                        or sources[source][start:end] != content
                        or metadata["chunk_size"] != 512 or metadata["overlap_tokens"] != 32
                        or source.lower()[:3] != collection.name.split("_")[1]
                        or chunk_id in self.chunks):
                    raise ValueError("C05 chunk lineage or content mismatch")
                self.chunks[chunk_id] = Chunk(chunk_id, source, start, end, content)
        if set(sources) != {chunk.source for chunk in self.chunks.values()}:
            raise ValueError("C05 index does not cover the full synthetic corpus")
        if encoder is None:
            sys.path.insert(0, str(C05 / "src"))
            from embeddings import Embedder
            encoder = Embedder(device="cpu", batch_size=4)
        self.encoder = encoder

    def __call__(self, question):
        vector, = self.encoder.encode([question])
        matches = []
        for collection in self.collections:
            result = collection.query(query_embeddings=[vector], n_results=TOP_K,
                                      include=["distances"])
            matches.extend(zip(result["distances"][0], result["ids"][0], strict=True))
        return [(self.chunks[chunk_id], distance)
                for distance, chunk_id in sorted(matches)[:TOP_K]]
