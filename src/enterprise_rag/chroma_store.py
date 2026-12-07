"""Owned local Chroma resource for the default tenant and database."""

import sqlite3
from contextlib import closing
from pathlib import Path

DISTANCE_METRIC = "cosine"


class ChromaStore:
    def __init__(self, path, *, existing):
        from chromadb import DEFAULT_DATABASE, DEFAULT_TENANT, PersistentClient
        from chromadb.config import Settings

        self._path = Path(path).resolve()
        if existing and not self._database_file.is_file():
            raise ValueError("C05 persisted Chroma database is missing")
        self._tenant = DEFAULT_TENANT
        self._database = DEFAULT_DATABASE
        self._existing = existing
        self._client = PersistentClient(
            path=str(self._path), tenant=self._tenant, database=self._database,
            settings=Settings(chroma_api_impl="chromadb.api.rust.RustBindingsAPI",
                              anonymized_telemetry=False,
                              migrations="validate" if existing else "apply"),
        )

    @classmethod
    def create(cls, path):
        return cls(path, existing=False)

    @classmethod
    def open_existing(cls, path):
        return cls(path, existing=True)

    @property
    def path(self):
        return self._path

    @property
    def _database_file(self):
        return self.path / "chroma.sqlite3"

    def require_open(self):
        if self._client is None:
            raise RuntimeError("Chroma store is closed")

    @property
    def client(self):
        self.require_open()
        if (self._client.tenant, self._client.database) != (self._tenant, self._database):
            raise ValueError("Chroma store requires the default tenant and database")
        return self._client

    def build_client(self):
        client = self.client
        if self._existing:
            raise ValueError("Index writing requires a build-mode Chroma store")
        return client

    def verify_dimensions(self, names, dimension):
        self.client  # Check that the queried namespace still matches the SQLite scope.
        with closing(sqlite3.connect(self._database_file.as_uri() + "?mode=ro", uri=True)) as db:
            rows = db.execute(
                """SELECT c.name, c.dimension FROM collections c
                   JOIN databases d ON c.database_id = d.id
                   WHERE d.tenant_id = ? AND d.name = ?""",
                (self._tenant, self._database),
            ).fetchall()
        if any((name, dimension) not in rows for name in names):
            raise ValueError("Expected C05 collection or embedding dimension is missing")

    def close(self):
        if self._client is not None:
            self._client.close()
            self._client = None

    def __enter__(self):
        self.require_open()
        return self

    def __exit__(self, *_):
        self.close()
