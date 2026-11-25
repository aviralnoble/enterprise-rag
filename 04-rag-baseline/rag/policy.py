"""Controlled policy for the verified C05 synthetic fixtures."""

import json
import re
from pathlib import Path

POLICY = Path(__file__).resolve().parents[1] / "config" / "policy.json"
MASK = "[withheld]"


class Policy:
    def __init__(self, sources):
        self.values = json.loads(POLICY.read_text(encoding="utf-8"))
        self.pattern = re.compile("|".join(map(re.escape, self.values.values())), re.IGNORECASE)
        self.spans = {source: [match.span() for match in self.pattern.finditer(text)]
                      for source, text in sources.items()}
        if any(not any(value.casefold() in text.casefold() for text in sources.values())
               for value in self.values.values()):
            raise ValueError("Restricted fixture value is missing from the corpus")

    def contains_restricted(self, value):
        return self.pattern.search(value) is not None

    def redact(self, value):
        if isinstance(value, str):
            return self.pattern.sub(MASK, value)
        if isinstance(value, list):
            return [self.redact(item) for item in value]
        if isinstance(value, dict):
            return {self.redact(key): self.redact(item) for key, item in value.items()}
        return value

    def filter(self, retrieved):
        permitted, excluded = [], []
        for chunk, _ in retrieved:
            segments = []
            cursor = chunk.start
            for start, end in self.spans[chunk.source]:
                if end <= chunk.start or start >= chunk.end:
                    continue
                segments.append(chunk.text[cursor - chunk.start:max(chunk.start, start) - chunk.start])
                segments.append(MASK)
                cursor = min(end, chunk.end)
            if segments:
                excluded.append({"id": chunk.id, "reason": "restricted_span_removed"})
            segments.append(chunk.text[cursor - chunk.start:])
            clean = "".join(segments)
            if clean.replace(MASK, "").strip():
                permitted.append({"id": chunk.id, "source": chunk.source, "text": clean})
        return permitted, excluded
