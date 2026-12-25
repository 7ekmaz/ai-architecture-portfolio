"""One trace per question: what happened at every hop, and how long it took."""
import json
import time
import uuid
from contextlib import contextmanager

from .chatbot_db import now


class Trace:
    def __init__(self, user_id, question, config_version):
        self.started = time.perf_counter()
        self.data = {"trace_id": uuid.uuid4().hex[:12], "time": now(), "user": user_id, "question": question,
                     "config_version": config_version, "hops": []}

    @contextmanager
    def hop(self, name):
        started = time.perf_counter()
        entry = {"name": name, "ms": 0.0, "detail": ""}
        self.data["hops"].append(entry)
        try:
            yield entry
        finally:
            entry["ms"] = round((time.perf_counter() - started) * 1000, 1)

    def finish(self, **fields):
        self.data.update(fields, total_ms=round((time.perf_counter() - self.started) * 1000, 1))
        return self.data


def write(trace, path):
    with open(path, "a", encoding="utf-8") as log:
        log.write(json.dumps(trace, ensure_ascii=False) + "\n")
