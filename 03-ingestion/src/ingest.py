"""Build all nine C05 Chroma collections from version-controlled Markdown fixtures."""
import argparse
import json
from pathlib import Path

from enterprise_rag.chroma_store import ChromaStore
from enterprise_rag.index_profiles import (
    C05_COLLECTION_METADATA, C05_DOCUMENT_COUNT, C05_DOCUMENT_VERSION, C05_PREFIX,
)
from enterprise_rag.chunking import SIZES
from enterprise_rag.embeddings import Embedder, MODEL_NAME
from enterprise_rag.ingestion import make_plan as build_plan
from enterprise_rag.ingestion import plan_fingerprint, write_index
from enterprise_rag.source_integrity import load_documents

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data'
DB = ROOT / '.chroma'
SETS = {'ds1': 'ds1-short', 'ds2': 'ds2-medium', 'ds3': 'ds3-long'}


def documents():
    return load_documents(DATA, expected_count=C05_DOCUMENT_COUNT)


def make_plan(tokenizer, sizes=SIZES):
    plan = build_plan(documents(), tokenizer, sizes=sizes, collection_prefix=C05_PREFIX,
                      document_version=C05_DOCUMENT_VERSION)
    if len(plan) != len(SETS) * len(sizes):
        raise AssertionError('Unexpected number of independent collections')
    return plan


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--device', choices=['cpu','cuda'], default='cpu')
    p.add_argument('--batch-size', type=int, default=4)
    p.add_argument('--db', type=Path, default=DB)
    args = p.parse_args()
    encoder = Embedder(device=args.device, batch_size=args.batch_size)
    plan = make_plan(encoder.tokenizer)
    fingerprint = plan_fingerprint(plan)
    with ChromaStore.create(args.db) as store:
        write_index(plan, encoder, store, collection_metadata=C05_COLLECTION_METADATA)
    summary = {'model': MODEL_NAME, 'revision': encoder.revision,
               'device': args.device, 'plan_sha256': fingerprint,
               'chunk_counts': {name: len(rows) for name, rows in sorted(plan.items())}}
    out = ROOT / 'results' / 'last_build.json'
    out.write_text(json.dumps(summary, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(summary, indent=2))

if __name__ == '__main__':
    main()
