from copy import deepcopy

import sys

import pytest

import run_baseline

from enterprise_rag.chroma_store import DISTANCE_METRIC, ChromaStore
from enterprise_rag.embeddings import VECTOR_DIMENSION
from enterprise_rag.index_profiles import C05_COLLECTION_METADATA
from enterprise_rag.ingestion import write_index
from enterprise_rag.source_integrity import digest
from rag import retrieval


NAME = "c05_ds1_512"
SOURCES = {"DS1-01": "A synthetic fixture."}


class StubEncoder:
    def encode(self, texts):
        return [[1.0] + [0.0] * (VECTOR_DIMENSION - 1) for _ in texts]


@pytest.fixture
def index_data(monkeypatch):
    monkeypatch.setattr(retrieval, "C05_COLLECTIONS", {NAME: 1})
    text = SOURCES["DS1-01"]
    return {
        NAME: [{
            "id": "fixture", "text": text,
            "metadata": {
                "document_id": "DS1-01", "start_char": 0, "end_char": len(text),
                "chunk_size": 512, "overlap_tokens": 32, "document_version": 1,
                "source_hash": digest(text), "chunk_sha256": digest(text),
            },
        }],
    }


def test_canonical_path_and_resource_lifetime(tmp_path, monkeypatch, index_data):
    monkeypatch.chdir(tmp_path)
    encoder = StubEncoder()
    with ChromaStore.create("store") as build:
        assert build.path == (tmp_path / "store").resolve()
        assert build.client.get_settings().migrations == "apply"
        assert build.client.get_settings().persist_directory == str(build.path)
        write_index(index_data, encoder, build, collection_metadata=C05_COLLECTION_METADATA)
        query = retrieval.Retrieval(build, SOURCES, encoder)
        assert query("probe")[0][0].id == "fixture"
        assert build.client.get_collection(NAME).count() == 1
    with pytest.raises(RuntimeError, match="closed"):
        query("probe")
    build.close()

    with ChromaStore.open_existing(tmp_path / "store") as reopened:
        assert reopened.path == build.path
        assert reopened.client.get_settings().migrations == "validate"
        assert retrieval.Retrieval(reopened, SOURCES, encoder)("probe")
        with pytest.raises(ValueError, match="build-mode"):
            write_index(index_data, encoder, reopened, collection_metadata=C05_COLLECTION_METADATA)
        monkeypatch.setattr(reopened.client, "database", "wrong_database")
        with pytest.raises(ValueError, match="default tenant and database"):
            retrieval.Retrieval(reopened, SOURCES, encoder)
    with pytest.raises(RuntimeError, match="closed"):
        reopened.require_open()


def test_retrieval_cannot_accept_independent_client(tmp_path):
    with pytest.raises(TypeError, match="unexpected keyword argument"):
        retrieval.Retrieval(tmp_path, SOURCES, client=object())


@pytest.mark.parametrize(("field", "bad_value", "error"), [
    ("cycle", "bad", "cycle metadata"),
    ("model", "bad", "model metadata"),
    ("source_hash", "bad", "source_hash metadata"),
    ("chunk_sha256", "bad", "chunk_sha256 metadata"),
    ("document_version", 2, "document_version metadata"),
    ("end_char", 1, "lineage or content mismatch"),
    ("count", 2, "collection configuration"),
    ("dimension", 3, "dimension is missing"),
    ("metric", "l2", "collection configuration"),
    ("missing", True, "dimension is missing"),
])
def test_incompatible_collection(tmp_path, index_data, field, bad_value, error):
    encoder = StubEncoder()
    meta = dict(C05_COLLECTION_METADATA)
    row = index_data[NAME][0]
    if field in meta:
        meta[field] = bad_value
    if field in row["metadata"]:
        row["metadata"][field] = bad_value
    with ChromaStore.create(tmp_path / "store") as store:
        if field != "missing":
            collection = store.client.create_collection(
                NAME, metadata=meta,
                configuration={"hnsw": {"space": bad_value if field == "metric" else DISTANCE_METRIC}},
            )
            rows = [row]
            if field == "count":
                second = deepcopy(row)
                second["id"] = "extra"
                rows.append(second)
            vectors = [[1.0, 0.0, 0.0]] if field == "dimension" else encoder.encode(rows)
            collection.add(ids=[r["id"] for r in rows], documents=[r["text"] for r in rows],
                           metadatas=[r["metadata"] for r in rows], embeddings=vectors)
        with pytest.raises(ValueError, match=error):
            retrieval.Retrieval(store, SOURCES, encoder)


def test_failed_build_closes_owner_and_incomplete_index_cannot_be_queried(tmp_path, index_data):
    class BrokenEncoder:
        def encode(self, _):
            raise RuntimeError("fixture encoder failure")

    path = tmp_path / "failed"
    with pytest.raises(RuntimeError, match="fixture encoder failure"):
        with ChromaStore.create(path) as build:
            write_index(index_data, BrokenEncoder(), build,
                        collection_metadata=C05_COLLECTION_METADATA)
    with pytest.raises(RuntimeError, match="closed"):
        build.require_open()
    assert (path / "chroma.sqlite3").is_file()
    with ChromaStore.open_existing(path) as reopened:
        with pytest.raises(ValueError, match="dimension is missing"):
            retrieval.Retrieval(reopened, SOURCES, StubEncoder())


def test_baseline_resolves_db_against_repository_root(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["run_baseline", "--live", "--db", "03-ingestion/.chroma"])
    monkeypatch.setattr(run_baseline, "runtime_settings", lambda: ({}, False))
    monkeypatch.setattr(run_baseline, "execute", lambda path, _env, _tracing: path)
    assert run_baseline.main() == (run_baseline.ROOT / "03-ingestion/.chroma").resolve()
