"""Loads config.json (the Admin Guardrail Config) and the optional .env file."""
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VAR = ROOT / "var"                      # created at run time, never committed


def load_env(path=ROOT / ".env"):
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        key, separator, value = line.strip().partition("=")
        if separator and value.strip() and not key.startswith("#"):
            os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


def load_config(overrides=()):
    """`overrides` are "a.b=value" strings, so an evaluation can try a setting without editing the file."""
    config = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    for item in overrides:
        path, _, raw = item.partition("=")
        *parents, leaf = path.split(".")
        node = config
        for parent in parents:
            node = node.get(parent, {})
        if leaf not in node:
            raise SystemExit(f"Unknown setting: {path}")
        try:
            node[leaf] = json.loads(raw)
        except json.JSONDecodeError:
            node[leaf] = raw
    return config


def load_prompt(name):
    return (ROOT / "prompts" / f"{name}.txt").read_text(encoding="utf-8").strip()
