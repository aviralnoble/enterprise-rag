from enterprise_rag.source_integrity import digest, read_source
from ingest import documents, DATA, SETS
from evaluate import verify_questions
import json
import pytest


@pytest.mark.parametrize("ending", ["\n", "\r\n", "\r"])
def test_source_line_endings(tmp_path, ending):
    canonical = "Fixture café\nsecond line\n"
    path = tmp_path / "source.md"
    path.write_bytes(canonical.replace("\n", ending).encode("utf-8"))
    assert read_source(path, digest(canonical)) == canonical


@pytest.mark.parametrize("raw, error", [
    (b"changed\n", ValueError),
    (b"fixture\xff", UnicodeDecodeError),
    (b"\xef\xbb\xbffixture\n", ValueError),
])
def test_source_rejects_noncanonical_content(tmp_path, raw, error):
    path = tmp_path / "source.md"
    path.write_bytes(raw)
    with pytest.raises(error):
        read_source(path, digest("fixture\n"))

def test_source_manifest_integrity():
    docs=documents()
    assert len(docs)==30
    assert {r['set_id'] for r,_ in docs}==set(SETS)
    assert all(len([1 for r,_ in docs if r['set_id']==s])==10 for s in SETS)

def test_ground_truth_offsets():
    docs=documents()
    questions=json.loads((DATA/'questions.json').read_text(encoding='utf-8'))
    verify_questions(questions, {r['document_id']: t for r,t in docs})
