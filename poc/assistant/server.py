"""A small web server for the demo page. It listens on this computer only."""
import json
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .settings import ROOT, VAR
from .trace import write

PAGE = Path(__file__).with_name("page.html")


def make_handler(assistant):
    service, gateway = assistant.query_service, assistant.llm_gateway
    tools, chatbot_db = service.tool_gateway, assistant.chatbot_db

    def state(_):
        documents = assistant.vector_db.documents().values()
        return {"users": {name: user["label"] for name, user in assistant.config["users"].items()},
                "config_version": assistant.config["config_version"], "providers": gateway.status(),
                "primary": gateway.primary(), "vector_db_down": service.vector_db_down,
                "held": [{"title": d["title"], "reason": d["reason"]} for d in documents if d["status"] != "indexed"],
                "approvals": chatbot_db.approvals()}

    def ask(body):
        trace = service.ask(body["user"], body["conversation"], body["question"])
        write(trace, VAR / "traces.jsonl")
        return trace

    def outage(body):
        if body["part"] == "vector_db":
            service.vector_db_down = body["down"]
        else:
            name = gateway.primary()
            (gateway.simulated_outages.add if body["down"] else gateway.simulated_outages.discard)(name)
            if not body["down"]:
                gateway.breakers[name].success()
        return state(None)

    def decide(body):
        return {"message": tools.decide(body["approval_id"], body["approve"], body["user"]), **state(None)}

    def feedback(body):
        return {"saved": chatbot_db.add_feedback(body["trace_id"], "up" if body["up"] else "down")}

    def run_script(name, *options):
        """The page shows the output of the same scripts a developer or CI runs, not a copy of their logic."""
        done = subprocess.run([sys.executable, str(ROOT / "evals" / name), "--json", *options], capture_output=True, timeout=60)
        return json.loads(done.stdout.decode("utf-8"))

    def gate(body):
        return run_script("run_evals.py", *(["--set", "retrieval.min_rerank_score=0"] if body.get("break_it") else []))

    def monitoring(_):
        return {"report": run_script("weekly_review.py")}

    routes = {"/api/gate": gate, "/api/monitoring": monitoring, "/api/state": state, "/api/ask": ask, "/api/outage": outage, "/api/decide": decide, "/api/feedback": feedback}

    class Handler(BaseHTTPRequestHandler):
        def _send(self, status, content, content_type):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

        def _json(self, status, value):
            self._send(status, json.dumps(value, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

        def do_GET(self):
            if self.path == "/":
                self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
            else:
                self._json(404, {"error": "not found"})

        def do_POST(self):
            # Requiring JSON means a web page on another site cannot post here without the browser blocking it.
            if self.path not in routes or self.headers.get("Content-Type") != "application/json":
                return self._json(404, {"error": "not found"})
            try:
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                self._json(200, routes[self.path](body))
            except (KeyError, ValueError, PermissionError) as error:
                self._json(400, {"error": str(error)})

        def log_message(self, *args):
            pass

    return Handler


def serve(assistant, port):
    assistant.llm_gateway.start_health_checks()
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(assistant))
    print(f"Open http://127.0.0.1:{port} (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("Stopped.")
