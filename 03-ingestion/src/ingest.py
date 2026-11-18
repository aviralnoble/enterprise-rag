"""Build all nine C05 Chroma collections from version-controlled Markdown fixtures."""
import argparse
import json
import hashlib
import sys
from pathlib import Path

from chunking import SIZES, split, digest
from embeddings import Embedder, MODEL_NAME

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data'
DB = ROOT / '.chroma'
SETS = {'ds1': 'ds1-short', 'ds2': 'ds2-medium', 'ds3': 'ds3-long'}


def documents():
    manifest = json.loads((DATA / 'manifest.json').read_text(encoding='utf-8'))
    result = []
    for record in manifest['documents']:
        source = DATA / record['path']
        if not source.is_file():
            raise ValueError(f'Missing document {source}')
        raw = source.read_bytes()
        source_hash = hashlib.sha256(raw).hexdigest()
        if source_hash != record['source_sha256']:
            raise ValueError(f'Source hash mismatch: {source}')
        content = raw.decode('utf-8')
        if not content.strip() or '\x00' in content:
            raise ValueError(f'Invalid source text {source}')
        result.append((record, content))
    assert len(result) == 30 and len({r['document_id'] for r, _ in result}) == 30
    return result


def make_plan(tokenizer):
    plan = {}
    for record, content in documents():
        for size in SIZES:
            name = f"c05_{record['set_id']}_{size}"
            plan.setdefault(name, [])
            for chunk in split(content, record['document_id'], size, tokenizer):
                meta = dict(document_id=record['document_id'], set_id=record['set_id'],
                            source_path=record['path'], source_hash=record['source_sha256'],
                            preprocessed_hash=digest(content), document_version=1,
                            chunk_index=chunk.chunk_index, chunk_size=size,
                            overlap_tokens=chunk.overlap, start_char=chunk.start_char,
                            end_char=chunk.end_char, chunk_sha256=digest(chunk.text),
                            token_count=chunk.token_count)
                plan[name].append({'id': chunk.chunk_id, 'text': chunk.text, 'metadata': meta})
    if len(plan) != 9:
        raise AssertionError('Expected nine independent collections')
    return plan


def plan_fingerprint(plan):
    rows = [[name, item['id'], item['text'], item['metadata']]
            for name, items in sorted(plan.items()) for item in items]
    return digest(json.dumps(rows, sort_keys=True, ensure_ascii=False))


def write_index(plan, embedder, db_path=DB):
    import chromadb
    client = chromadb.PersistentClient(path=str(db_path))
    for name, rows in sorted(plan.items()):
        # Rebuilding one configuration replaces exactly its prior collection.
        try:
            client.delete_collection(name)
        except chromadb.errors.NotFoundError:
            pass
        collection = client.create_collection(name=name, configuration={'hnsw': {'space': 'cosine'}},
                                             metadata={'cycle': 'C05', 'model': MODEL_NAME})
        for begin in range(0, len(rows), 16):
            batch = rows[begin:begin+16]
            vectors = embedder.encode([r['text'] for r in batch])
            collection.add(ids=[r['id'] for r in batch],
                           documents=[r['text'] for r in batch],
                           metadatas=[r['metadata'] for r in batch], embeddings=vectors)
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
    return client


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--device', choices=['cpu','cuda'], default='cpu')
    p.add_argument('--batch-size', type=int, default=4)
    p.add_argument('--db', type=Path, default=DB)
    args = p.parse_args()
    encoder = Embedder(device=args.device, batch_size=args.batch_size)
    plan = make_plan(encoder.tokenizer)
    fingerprint = plan_fingerprint(plan)
    write_index(plan, encoder, args.db)
    summary = {'model': MODEL_NAME, 'revision': encoder.revision,
               'device': args.device, 'plan_sha256': fingerprint,
               'chunk_counts': {name: len(rows) for name, rows in sorted(plan.items())}}
    out = ROOT / 'results' / 'last_build.json'
    out.write_text(json.dumps(summary, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(summary, indent=2))

if __name__ == '__main__':
    main()
