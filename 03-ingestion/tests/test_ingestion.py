from ingest import documents, DATA, SETS
from evaluate import verify_questions
import json

def test_source_manifest_integrity():
    docs=documents()
    assert len(docs)==30
    assert {r['set_id'] for r,_ in docs}==set(SETS)
    assert all(len([1 for r,_ in docs if r['set_id']==s])==10 for s in SETS)

def test_ground_truth_offsets():
    docs=documents()
    questions=json.loads((DATA/'questions.json').read_text(encoding='utf-8'))
    verify_questions(questions, {r['document_id']: t for r,t in docs})
