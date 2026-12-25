"""Failover drill: what does an employee notice when the primary model dies?

Starts two fake model servers on this computer, asks a question every 100 ms, breaks the first server, and
measures. Two kinds of failure behave very differently: a crash refuses the call at once, a hang keeps it waiting.

    python poc/evals/failover_drill.py
"""
import json
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from assistant.llm_gateway import LLMGateway                # noqa: E402
from assistant.settings import load_config                  # noqa: E402

PROMPT = {"system": "test", "user": "test", "question": "test", "sources": [], "tool_results": []}


class FakeModelServer:
    def __init__(self, port=0):
        self.hanging = threading.Event()
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                if owner.hanging.is_set():
                    time.sleep(30)
                time.sleep(0.05)
                body = json.dumps({"choices": [{"message": {"content": "ok"}}]}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def crash(self):
        self.server.shutdown()
        self.server.server_close()


def ask(gateway, seconds):
    """Ask again and again for a while. Returns [(provider, ms)]; provider is None if no answer came back."""
    answers, stop = [], time.monotonic() + seconds
    while time.monotonic() < stop:
        started = time.perf_counter()
        try:
            provider = gateway.complete("generate", PROMPT).provider
        except Exception:                                   # noqa: BLE001 - any error counts as a lost answer
            provider = None
        answers.append((provider, (time.perf_counter() - started) * 1000))
        time.sleep(0.1)
    return answers


def drill(kind):
    config = load_config()
    rules = config["llm_gateway"]
    timeout, open_for = rules["providers"]["groq"]["timeout_s"], 3
    primary, fallback = FakeModelServer(), FakeModelServer()
    model = {"generate": {"name": "fake", "family": "fake"}}
    rules.update(roles={"generate": ["primary", "fallback"]}, open_for_s=open_for, providers={
        "primary": {"base_url": f"http://127.0.0.1:{primary.port}", "timeout_s": timeout, "models": model},
        "fallback": {"base_url": f"http://127.0.0.1:{fallback.port}", "timeout_s": timeout, "models": model}})
    gateway = LLMGateway(config)

    before = ask(gateway, 1)
    broken_at = time.monotonic()
    primary.crash() if kind == "crash" else primary.hanging.set()
    slow = []
    while gateway.breakers["primary"].allows_call():        # until the circuit opens
        slow += ask(gateway, 0.01)
    opened_after = time.monotonic() - broken_at
    after = ask(gateway, 1)

    if kind == "crash":
        primary = FakeModelServer(primary.port)
    else:
        primary.hanging.clear()
    back_at = time.monotonic()
    while gateway.complete("generate", PROMPT).provider != "primary":
        time.sleep(0.05)
    back_after = time.monotonic() - back_at

    lost = sum(provider is None for provider, _ in before + slow + after)
    middle = sorted(ms for _, ms in after)[len(after) // 2]
    primary.crash()
    fallback.crash()
    return "\n".join([
        f"\nThe primary model {'crashes' if kind == 'crash' else 'hangs'}",
        f"  answers lost: {lost} of {len(before + slow + after)}",
        f"  questions that had to wait: {len(slow)}, the slowest took {max(ms for _, ms in slow) / 1000:.1f} s",
        f"  circuit open after {opened_after:.1f} s; from then on the fallback answers in {middle:.0f} ms",
        f"  back on the primary {back_after:.1f} s after it recovered (trial call every {open_for} s in this drill, "
        f"every {load_config()['llm_gateway']['open_for_s']} s in config.json)"])


if __name__ == "__main__":
    with ThreadPoolExecutor() as pool:                      # the two drills use separate servers
        print("\n".join(pool.map(drill, ["crash", "hang"])))
