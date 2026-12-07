import json
import subprocess
import sys
import textwrap

import pytest

from enterprise_rag.source_integrity import digest, load_documents


def write_corpus(data_dir, document_ids):
    records = []
    for index, document_id in enumerate(document_ids):
        text = f"Fixture {index}\n"
        source = data_dir / f"source-{index}.md"
        source.write_bytes(text.encode("utf-8"))
        records.append({"document_id": document_id, "path": source.name, "source_sha256": digest(text)})
    (data_dir / "manifest.json").write_text(json.dumps({"documents": records}), encoding="utf-8")
    return records


INVALID_CORPORA = [
    (("A",), "Expected 2 documents, found 1"),
    (("A", "A"), "Duplicate document IDs: expected 2 unique IDs, found 1"),
]


def test_load_documents_preserves_valid_records_and_order(tmp_path):
    records = write_corpus(tmp_path, ("B", "A"))
    assert load_documents(tmp_path, expected_count=2) == [
        (records[0], "Fixture 0\n"),
        (records[1], "Fixture 1\n"),
    ]


@pytest.mark.parametrize(("document_ids", "message"), INVALID_CORPORA)
def test_load_documents_rejects_invalid_corpus(tmp_path, document_ids, message):
    write_corpus(tmp_path, document_ids)
    with pytest.raises(ValueError) as failure:
        load_documents(tmp_path, expected_count=2)
    assert str(failure.value) == message


@pytest.mark.parametrize(("document_ids", "message"), INVALID_CORPORA)
def test_corpus_validation_survives_optimization(tmp_path, document_ids, message):
    write_corpus(tmp_path, document_ids)
    probe = textwrap.dedent("""
        import sys
        from pathlib import Path
        from enterprise_rag.source_integrity import load_documents

        if not sys.flags.optimize:
            raise RuntimeError("Expected Python optimization to be enabled")
        try:
            load_documents(Path.cwd(), expected_count=2)
        except ValueError as error:
            if str(error) != sys.argv[1]:
                raise
        else:
            raise RuntimeError("Invalid corpus accepted under optimization")
    """)
    subprocess.run([sys.executable, "-I", "-B", "-O", "-c", probe, message],
                   cwd=tmp_path, check=True)
