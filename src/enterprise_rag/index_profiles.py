"""Compatibility values for the synthetic C05 corpus and C06 index."""

from types import MappingProxyType

from .chunking import overlap_for
from .embeddings import MODEL_NAME

C05_PREFIX = "c05"
C05_DOCUMENT_COUNT = 30
C05_DOCUMENT_VERSION = 1
C05_COLLECTION_METADATA = MappingProxyType({"cycle": "C05", "model": MODEL_NAME})
C05_CHUNK_SIZE = 512
C05_OVERLAP = overlap_for(C05_CHUNK_SIZE)
C05_COLLECTIONS = MappingProxyType({
    f"{C05_PREFIX}_{name}_{C05_CHUNK_SIZE}": count
    for name, count in (("ds1", 20), ("ds2", 30), ("ds3", 57))
})
C05_LOCAL_REVISION = "e7f32e3c00f91d699e8c43b53106206bcc72bb22"
