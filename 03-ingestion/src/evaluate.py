"""Passage-grounded evaluation, never document-ID-only relevance.

Hit@k and MRR use 'fully sufficient evidence in a single retrieved chunk'.
Coverage@5 unions retrieved source spans and checks fraction of evidence characters.
"""
import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path

from enterprise_rag.chroma_store import ChromaStore
from enterprise_rag.chunking import SIZES
from enterprise_rag.embeddings import Embedder
from enterprise_rag.index_profiles import C05_PREFIX
from ingest import DATA, DB, ROOT, SETS, documents


def evidence_coverage(items, spans):
    """Fraction of evidence characters covered by union of retrieved source spans."""
    total = 0
    covered = 0
    for span in spans:
        lo, hi = span['start_char'], span['end_char']
        total += hi-lo
        intervals = sorted((max(lo, it['start_char']), min(hi, it['end_char']))
                           for it in items if it['document_id'] == span['document_id'])
        right = lo
        for start, end in intervals:
            if end > right:
                covered += max(0, end-max(start, right))
                right = end
    return covered/total if total else 0.0


def sufficient(item, spans):
    """All required evidence spans must fit inside the same retrieved chunk."""
    return all(item['document_id'] == span['document_id'] and
               item['start_char'] <= span['start_char'] and
               item['end_char'] >= span['end_char'] for span in spans)


def verify_questions(questions, source):
    if len(questions) != 90 or len({q['question_id'] for q in questions}) != 90:
        raise ValueError('Expected 90 uniquely identified questions')
    counts = defaultdict(int)
    for q in questions:
        counts[q['set_id']] += 1
        if not q['question'].strip() or not q['evidence']:
            raise ValueError('Invalid question or evidence')
        for ev in q['evidence']:
            text = source[ev['document_id']]
            if text[ev['start_char']:ev['end_char']] != ev['quote']:
                raise ValueError(f"Invalid evidence offsets for {q['question_id']}")
    if dict(counts) != {'ds1':30, 'ds2':30, 'ds3':30}:
        raise ValueError(f'Question imbalance: {counts}')


def evaluate(db_path=DB, device='cpu', batch_size=4):
    sources = {r['document_id']: text for r, text in documents()}
    questions = json.loads((DATA/'questions.json').read_text(encoding='utf-8'))
    verify_questions(questions, sources)
    encoder = Embedder(device=device, batch_size=batch_size)
    with ChromaStore.open_existing(db_path) as store:
        client = store.client
        results = []
        for set_id in SETS:
            questions_for_set = [q for q in questions if q['set_id'] == set_id]
            query_vectors = encoder.encode([q['question'] for q in questions_for_set])
            for size in SIZES:
                name = f'{C05_PREFIX}_{set_id}_{size}'
                collection = client.get_collection(name)
                if collection.count() < 5:
                    raise ValueError(f'Not enough indexed chunks: {name}')
                for q, vec in zip(questions_for_set, query_vectors):
                    retrieved = collection.query(query_embeddings=[vec], n_results=5,
                                                 include=['metadatas','distances'])
                    records = retrieved['metadatas'][0]
                    rank = next((i+1 for i, item in enumerate(records)
                                 if sufficient(item, q['evidence'])), None)
                    results.append({'collection': name, 'set_id': set_id, 'chunk_size': size,
                                    'question_id': q['question_id'],
                                    'hit1': int(rank is not None and rank<=1),
                                    'hit3': int(rank is not None and rank<=3),
                                    'hit5': int(rank is not None),
                                    'rr': 1.0/rank if rank else 0.0,
                                    'coverage5': evidence_coverage(records, q['evidence']),
                                    'first_sufficient_rank': rank or '',
                                    'retrieved_ids': '|'.join(retrieved['ids'][0])})
    out = ROOT/'results'
    out.mkdir(exist_ok=True)
    with (out/'per_question.csv').open('w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=list(results[0]))
        writer.writeheader(); writer.writerows(results)
    summary = []
    for set_id in SETS:
        for size in SIZES:
            group = [r for r in results if r['set_id']==set_id and r['chunk_size']==size]
            row = {'set_id':set_id, 'chunk_size':size, 'queries':len(group)}
            for metric in ('hit1','hit3','hit5','rr','coverage5'):
                row[metric] = round(sum(r[metric] for r in group)/len(group), 6)
            summary.append(row)
    with (out/'summary.csv').open('w', newline='', encoding='utf-8') as f:
        writer=csv.DictWriter(f, fieldnames=list(summary[0])); writer.writeheader();writer.writerows(summary)
    print(json.dumps(summary, indent=2))

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--device', default='cpu', choices=['cpu','cuda'])
    p.add_argument('--batch-size', type=int, default=4)
    p.add_argument('--db', type=Path, default=DB)
    a=p.parse_args(); evaluate(db_path=a.db, device=a.device, batch_size=a.batch_size)
