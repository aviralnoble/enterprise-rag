"""Optional integration test: needs Chroma, not the large embedding model."""
import pytest
from enterprise_rag.chroma_store import ChromaStore
from enterprise_rag.index_profiles import C05_COLLECTION_METADATA
from enterprise_rag.ingestion import write_index

class StubEmbedder:
    def encode(self, texts):
        return [[float((len(text)%7)+1), 0.5, 0.25] for text in texts]

def test_idempotent_collection_rebuild(tmp_path):
    pytest.importorskip('chromadb')
    plan={'c05_ds1_256':[{'id':'record_1','text':'synthetic document text',
                           'metadata':{'document_id':'DS1-01','start_char':0,'end_char':23}}]}
    with ChromaStore.create(tmp_path / "chroma") as store:
        write_index(plan, StubEmbedder(), store, collection_metadata=C05_COLLECTION_METADATA)
        first = store.client.get_collection("c05_ds1_256").get(include=["documents", "metadatas"])
        write_index(plan, StubEmbedder(), store, collection_metadata=C05_COLLECTION_METADATA)
        collection = store.client.get_collection("c05_ds1_256")
        assert first == collection.get(include=["documents", "metadatas"])
        assert collection.count() == 1
