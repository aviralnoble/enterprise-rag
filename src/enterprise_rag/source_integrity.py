"""Canonical source text and manifest integrity."""

import json
from hashlib import sha256


def digest(text: str) -> str:
    return sha256(text.encode('utf-8')).hexdigest()


def read_source(source, expected_hash, *, mismatch_message=None):
    # Universal newline decoding preserves the canonical character offsets.
    content = source.read_text(encoding='utf-8')
    if digest(content) != expected_hash:
        if mismatch_message is None:
            mismatch_message = f'Source hash mismatch: {source}'
        raise ValueError(mismatch_message)
    return content


def read_manifest(data_dir):
    return json.loads((data_dir / 'manifest.json').read_text(encoding='utf-8'))['documents']


def load_documents(data_dir, *, expected_count):
    result = []
    for record in read_manifest(data_dir):
        source = data_dir / record['path']
        if not source.is_file():
            raise ValueError(f'Missing document {source}')
        content = read_source(source, record['source_sha256'])
        if not content.strip() or '\x00' in content:
            raise ValueError(f'Invalid source text {source}')
        result.append((record, content))
    if len(result) != expected_count:
        raise ValueError(f'Expected {expected_count} documents, found {len(result)}')
    unique_count = len({record['document_id'] for record, _ in result})
    if unique_count != expected_count:
        raise ValueError(f'Duplicate document IDs: expected {expected_count} unique IDs, found {unique_count}')
    return result
