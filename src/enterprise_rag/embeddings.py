"""Explicit, shared embeddings for ingestion and query-time retrieval."""
import numpy as np

MODEL_NAME = 'Alibaba-NLP/gte-modernbert-base'
VECTOR_DIMENSION = 768
MODEL_REVISION = 'e7f32e3'  # Hugging Face revision; verify recorded resolved SHA locally.

class Embedder:
    def __init__(self, device='cpu', batch_size=4, revision=MODEL_REVISION):
        from sentence_transformers import SentenceTransformer
        from transformers import AutoTokenizer
        self.model = SentenceTransformer(MODEL_NAME, device=device, revision=revision)
        self.tokenizer = AutoTokenizer.from_pretrained(MODEL_NAME, revision=revision, use_fast=True)
        if not self.tokenizer.is_fast:
            raise RuntimeError('Fast tokenizer required for original-source offsets')
        self.batch_size = batch_size
        self.device = device
        self.revision = revision
        # Do not permit implicit model truncation.
        if self.model.max_seq_length < 1024:
            raise RuntimeError(f'Embedding model max_seq_length={self.model.max_seq_length} < 1024')

    def encode(self, texts):
        if not texts:
            return []
        max_allowed = int(self.model.max_seq_length)
        for text in texts:
            length = len(self.tokenizer(text, add_special_tokens=True, truncation=False)['input_ids'])
            if length > max_allowed:
                raise ValueError(f'Input of {length} tokens exceeds model limit {max_allowed}')
        vectors = self.model.encode(texts, batch_size=self.batch_size,
                                    convert_to_numpy=True, normalize_embeddings=True,
                                    show_progress_bar=False)
        vectors = np.asarray(vectors, dtype=np.float32)
        if vectors.ndim != 2 or vectors.shape[0] != len(texts) or vectors.shape[1] != VECTOR_DIMENSION:
            raise ValueError(f'Unexpected embedding shape {vectors.shape}')
        if not np.isfinite(vectors).all():
            raise ValueError('Non-finite embedding encountered')
        return vectors.tolist()
