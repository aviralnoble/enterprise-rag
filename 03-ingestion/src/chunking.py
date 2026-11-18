"""Deterministic token-window splitting with source-character spans.

The chunk budget includes the tokens introduced by the embedding model's
special-token encoding. Windows themselves are over content tokens.
"""
from dataclasses import dataclass
from hashlib import sha256

SIZES = (256, 512, 1024)

@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    text: str
    start_char: int
    end_char: int
    chunk_index: int
    source_id: str
    chunk_size: int
    overlap: int
    token_count: int


def digest(text: str) -> str:
    return sha256(text.encode('utf-8')).hexdigest()


def split(text: str, source_id: str, chunk_size: int, tokenizer) -> list[Chunk]:
    if chunk_size not in SIZES:
        raise ValueError(f'Unsupported chunk size: {chunk_size}')
    if not text.strip():
        raise ValueError('Empty document')
    overlap = chunk_size // 16
    overhead = tokenizer.num_special_tokens_to_add(pair=False)
    capacity = chunk_size - overhead
    if capacity <= overlap:
        raise ValueError('Tokenizer overhead consumes chunk capacity')
    # Fast tokenizers provide original character offsets. This is essential for lineage.
    encoded = tokenizer(text, add_special_tokens=False, return_offsets_mapping=True,
                        truncation=False)
    offsets = encoded['offset_mapping']
    if not offsets:
        raise ValueError('Tokenizer produced no content tokens')
    if any(e <= s for s, e in offsets):
        raise ValueError('Non-text/zero-length token offset; cannot preserve lineage')
    windows = []
    start = 0
    index = 0
    while start < len(offsets):
        end = min(len(offsets), start + capacity)
        start_char = offsets[start][0]
        end_char = offsets[end-1][1]
        value = text[start_char:end_char]
        # Token boundary normalization can sometimes change token counts;
        # ensure the real model-encoded text respects the configured limit.
        while end > start and len(tokenizer(value, add_special_tokens=True,
                                             truncation=False)['input_ids']) > chunk_size:
            end -= 1
            end_char = offsets[end-1][1]
            value = text[start_char:end_char]
        if end <= start:
            raise ValueError('Cannot make token-bounded chunk')
        total = len(tokenizer(value, add_special_tokens=True, truncation=False)['input_ids'])
        identifier = digest(f'{source_id}|{digest(text)}|{chunk_size}|{overlap}|{index}|{start_char}|{end_char}|{digest(value)}')[:32]
        windows.append(Chunk(identifier, value, start_char, end_char, index,
                             source_id, chunk_size, overlap, total))
        if end == len(offsets):
            break
        new_start = end - overlap
        if new_start <= start:
            raise ValueError('Nonprogressing chunk boundary')
        start = new_start
        index += 1
    # Character-level coverage verification, including any whitespace between offsets.
    for left, right in zip(windows, windows[1:]):
        if right.start_char > left.end_char:
            raise ValueError('Uncovered gap in source text')
    if text[:windows[0].start_char].strip() or text[windows[-1].end_char:].strip():
        raise ValueError('Uncovered non-whitespace source text')
    return windows
