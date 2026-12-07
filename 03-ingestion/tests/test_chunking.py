from enterprise_rag.chunking import split
from enterprise_rag.source_integrity import digest

class FakeTokenizer:
    """Fast-tokenizer-like whitespace offset stub; no external dependencies."""
    def num_special_tokens_to_add(self, pair=False):
        return 2
    def __call__(self, text, add_special_tokens=False, return_offsets_mapping=False, truncation=False):
        import re
        offsets = [(m.start(), m.end()) for m in re.finditer(r'\S+', text)]
        ids = list(range(len(offsets)+(2 if add_special_tokens else 0)))
        out={'input_ids':ids}
        if return_offsets_mapping:
            out['offset_mapping']=offsets
        return out

def test_all_sizes_and_overlap():
    text=' '.join(f'word{i}' for i in range(1250))
    for size in (256,512,1024):
        chunks = split(text, 'doc1', size, FakeTokenizer())
        assert len(chunks)>1
        assert all(ch.token_count<=size for ch in chunks)
        assert all(ch.overlap==size//16 for ch in chunks)
        assert all(text[ch.start_char:ch.end_char]==ch.text for ch in chunks)
        assert all(b.start_char<=a.end_char for a,b in zip(chunks, chunks[1:]))
        assert [c.chunk_id for c in chunks]==[c.chunk_id for c in split(text,'doc1',size,FakeTokenizer())]

def test_empty_source_rejected():
    import pytest
    with pytest.raises(ValueError):
        split('   ','x',256,FakeTokenizer())
