"""Optional integration test: needs Chroma, not the large embedding model."""
import pytest
from ingest import write_index

class StubEmbedder:
    def encode(self, texts):
        return [[float((len(text)%7)+1), 0.5, 0.25] for text in texts]

def test_idempotent_collection_rebuild(tmp_path):
    pytest.importorskip('chromadb')
    plan={'c05_ds1_256':[{'id':'record_1','text':'synthetic document text',
                           'metadata':{'document_id':'DS1-01','start_char':0,'end_char':23}}]}
    client=write_index(plan, StubEmbedder(), tmp_path/'chroma')
    first=client.get_collection('c05_ds1_256').get(include=['documents','metadatas'])
    client=write_index(plan, StubEmbedder(), tmp_path/'chroma')
    second=client.get_collection('c05_ds1_256').get(include=['documents','metadatas'])
    assert first==second
    assert client.get_collection('c05_ds1_256').count()==1
