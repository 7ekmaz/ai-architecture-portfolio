"""Start the demo: python poc/run.py [--port 8000] [--fresh]"""
import argparse
import shutil
import sys

from assistant.app import Assistant
from assistant.server import serve
from assistant.settings import VAR, load_config, load_env

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--fresh", action="store_true", help="delete earlier conversations and rebuild the index")
    options = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    if options.fresh and VAR.exists():
        shutil.rmtree(VAR)

    load_env()
    assistant = Assistant(load_config())
    print("Ingestion Service:", assistant.sync_policies())
    for document in assistant.vector_db.documents().values():
        if document["status"] != "indexed":
            print(f"  held back: {document['title']} ({document['reason']})")
    print("LLM Gateway:", ", ".join(p["provider"] + (" ready" if p["set_up"] else " not set up") for p in assistant.llm_gateway.status()))
    serve(assistant, options.port)
