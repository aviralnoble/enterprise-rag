"""Build chunk plans and write them to an explicit Chroma store."""

import json

from .chroma_store import DISTANCE_METRIC
from .chunking import split
from .source_integrity import digest


def make_plan(documents, tokenizer, *, sizes, collection_prefix, document_version):
    plan = {}
    for record, content in documents:
        for size in sizes:
            name = f"{collection_prefix}_{record['set_id']}_{size}"
            plan.setdefault(name, [])
            for chunk in split(content, record['document_id'], size, tokenizer):
                meta = dict(document_id=record['document_id'], set_id=record['set_id'],
                            source_path=record['path'], source_hash=record['source_sha256'],
                            preprocessed_hash=digest(content), document_version=document_version,
                            chunk_index=chunk.chunk_index, chunk_size=size,
                            overlap_tokens=chunk.overlap, start_char=chunk.start_char,
                            end_char=chunk.end_char, chunk_sha256=digest(chunk.text),
                            token_count=chunk.token_count)
                plan[name].append({'id': chunk.chunk_id, 'text': chunk.text, 'metadata': meta})
    return plan


def plan_fingerprint(plan):
    rows = [[name, item['id'], item['text'], item['metadata']]
            for name, items in sorted(plan.items()) for item in items]
    return digest(json.dumps(rows, sort_keys=True, ensure_ascii=False))


def write_index(plan, encoder, store, *, collection_metadata):
    import chromadb
    client = store.build_client()
    for name, rows in sorted(plan.items()):
        # Rebuilding one configuration replaces exactly its prior collection.
        try:
            client.delete_collection(name)
        except chromadb.errors.NotFoundError:
            pass
        collection = client.create_collection(name=name, configuration={'hnsw': {'space': DISTANCE_METRIC}},
                                             metadata=dict(collection_metadata))
        for begin in range(0, len(rows), 16):
            batch = rows[begin:begin+16]
            vectors = encoder.encode([r['text'] for r in batch])
            collection.add(ids=[r['id'] for r in batch],
                           documents=[r['text'] for r in batch],
                           metadatas=[r['metadata'] for r in batch], embeddings=vectors)
        if client.get_collection(name, embedding_function=None).metadata != dict(collection_metadata):
            raise RuntimeError(f'Collection metadata mismatch in {name}')
        if collection.count() != len(rows):
            raise RuntimeError(f'Count mismatch in {name}')
        stored = collection.get(include=['documents', 'metadatas'])
        expected = {r['id']: r for r in rows}
        if set(stored['ids']) != set(expected):
            raise RuntimeError(f'ID mismatch in {name}')
        for i, identifier in enumerate(stored['ids']):
            r = expected[identifier]
            if stored['documents'][i] != r['text'] or stored['metadatas'][i] != r['metadata']:
                raise RuntimeError(f'Document/metadata mismatch in {name}: {identifier}')
