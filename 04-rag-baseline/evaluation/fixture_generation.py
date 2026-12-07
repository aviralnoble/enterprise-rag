"""Context-only generation double for literal evidence probes."""

import json
import re

from rag.policy import MASK


def generate_fixture_answer(_prompt, payload, _schema):
    # Each nonblank question line is one literal excerpt to look for.
    requests = [line.strip() for line in payload["question"].splitlines() if line.strip()]
    excerpts = []
    citations = []
    for request in requests:
        # A redaction marker is not evidence, even if the question was
        # redacted to the same marker.
        if MASK.casefold() in request.casefold():
            continue
        for item in payload["context"]:
            match = re.search(re.escape(request), item["text"], re.IGNORECASE)
            if match:
                excerpts.append(match.group())
                citations.append(item["id"])
                break

    if not excerpts:
        status, reason = "abstained", "No requested excerpt was found in permitted context."
    elif len(excerpts) < len(requests):
        status, reason = "partial", "Some requested excerpts were absent from permitted context."
    else:
        status, reason = "answered", None
    return json.dumps({
        "status": status,
        "answer": "\n".join(excerpts) or "No matching evidence.",
        "citations": list(dict.fromkeys(citations)),
        "reason": reason,
    }), None
