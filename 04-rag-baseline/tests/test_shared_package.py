import subprocess
import sys
import textwrap


def test_installed_shared_modules_import_without_runtime_initialization(tmp_path):
    probe = textwrap.dedent("""
        import sys
        from importlib.metadata import version
        from pathlib import Path

        def guard(event, args):
            if event.startswith("socket.") or event == "sqlite3.connect":
                raise AssertionError(f"Unexpected runtime audit event: {event}")
            if event == "open" and isinstance(args[0], (str, bytes)):
                name = Path(args[0]).name if isinstance(args[0], str) else args[0].decode()
                if name.lower() in {".env", "chroma.sqlite3", "model.safetensors"}:
                    raise AssertionError(f"Unexpected runtime file: {name}")

        sys.addaudithook(guard)
        initial_path = sys.path.copy()
        from enterprise_rag import (chroma_store, chunking, embeddings, index_profiles,
                                    ingestion, source_integrity)
        assert version("enterprise-rag") == "0.1.0"
        assert sys.path == initial_path
        assert not {"torch", "transformers", "sentence_transformers",
                    "chromadb", "anthropic", "langsmith"}.intersection(sys.modules)
    """)
    subprocess.run([sys.executable, "-I", "-B", "-c", probe], cwd=tmp_path, check=True)
