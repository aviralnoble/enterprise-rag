"""Read the approved C05 collections and merge comparable cosine distances."""

from dataclasses import dataclass
from pathlib import Path

from enterprise_rag.chroma_store import DISTANCE_METRIC
from enterprise_rag.embeddings import VECTOR_DIMENSION
from enterprise_rag.index_profiles import (
    C05_CHUNK_SIZE, C05_COLLECTION_METADATA, C05_COLLECTIONS, C05_DOCUMENT_VERSION, C05_OVERLAP,
)
from enterprise_rag.source_integrity import digest, read_manifest, read_source

ROOT = Path(__file__).resolve().parents[2]
C05 = ROOT / "03-ingestion"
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
    sources = {}
    for row in read_manifest(data):
        # C05 offsets refer to the canonical LF fixtures regardless of checkout EOL.
        text = read_source(data / row["path"], row["source_sha256"],
                           mismatch_message="C05 synthetic fixture hash mismatch")
        sources[row["document_id"]] = text
    return sources


class Retrieval:
    def __init__(self, store, sources, encoder=None):
        self._store = store
        store.verify_dimensions(C05_COLLECTIONS, VECTOR_DIMENSION)
        self.collections = [store.client.get_collection(name, embedding_function=None)
                            for name in C05_COLLECTIONS]
        source_hashes = {source: digest(text) for source, text in sources.items()}
        self.chunks = {}
        for collection in self.collections:
            if (collection.count() != C05_COLLECTIONS[collection.name]
                    or collection.configuration["hnsw"]["space"] != DISTANCE_METRIC):
                raise ValueError("Unexpected C05 collection configuration")
            collection_metadata = collection.metadata or {}
            for key, value in C05_COLLECTION_METADATA.items():
                if collection_metadata.get(key) != value:
                    raise ValueError(f"Collection {collection.name} has incompatible {key} metadata")
            records = collection.get(include=["documents", "metadatas"])
            for chunk_id, content, metadata in zip(records["ids"], records["documents"],
                                                   records["metadatas"], strict=True):
                source = metadata["document_id"]
                start, end = metadata["start_char"], metadata["end_char"]
                if (source not in sources or not 0 <= start < end <= len(sources[source])
                        or sources[source][start:end] != content
                        or metadata["chunk_size"] != C05_CHUNK_SIZE or metadata["overlap_tokens"] != C05_OVERLAP
                        or source.lower()[:3] != collection.name.split("_")[1]
                        or chunk_id in self.chunks):
                    raise ValueError("C05 chunk lineage or content mismatch")
                if metadata.get("source_hash") != source_hashes[source]:
                    raise ValueError(f"Chunk {chunk_id} has incompatible source_hash metadata")
                if metadata.get("chunk_sha256") != digest(content):
                    raise ValueError(f"Chunk {chunk_id} has incompatible chunk_sha256 metadata")
                if (type(metadata.get("document_version")) is not int
                        or metadata["document_version"] != C05_DOCUMENT_VERSION):
                    raise ValueError(f"Chunk {chunk_id} has incompatible document_version metadata")
                self.chunks[chunk_id] = Chunk(chunk_id, source, start, end, content)
        if set(sources) != {chunk.source for chunk in self.chunks.values()}:
            raise ValueError("C05 index does not cover the full synthetic corpus")
        if encoder is None:
            from enterprise_rag.embeddings import Embedder

            encoder = Embedder(device="cpu", batch_size=4)
        self.encoder = encoder

    def __call__(self, question):
        self._store.require_open()
        vector, = self.encoder.encode([question])
        matches = []
        for collection in self.collections:
            result = collection.query(query_embeddings=[vector], n_results=TOP_K,
                                      include=["distances"])
            matches.extend(zip(result["distances"][0], result["ids"][0], strict=True))
        return [(self.chunks[chunk_id], distance)
                for distance, chunk_id in sorted(matches)[:TOP_K]]
