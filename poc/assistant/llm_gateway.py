"""LLM Gateway (Provider Adapters).

Callers ask for a role ("generate", "rewrite", "summarise", "judge"), never for a vendor. Each role has an
ordered list of providers in config.json. If one fails, the next is tried inside the same request, and a
circuit breaker stops the gateway from waiting for a provider it already knows is down.
"""
import json
import os
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field

from .offline_answerer import extract_answer


class ProviderError(Exception):
    def __init__(self, message, retry_after=None):
        super().__init__(message)
        self.retry_after = retry_after


@dataclass
class Completion:
    text: str
    provider: str
    model: str
    family: str
    tokens_in: int = 0
    tokens_out: int = 0
    usd: float = 0.0
    skipped: list = field(default_factory=list)      # providers passed over before this one, and why


class CircuitBreaker:
    """Closed: calls go through. After N failures in a row it opens, and one trial call is allowed later."""

    def __init__(self, failures_to_open, open_for_s):
        self.failures_to_open, self.open_for_s = failures_to_open, open_for_s
        self.failures, self.open_until = 0, 0.0

    def allows_call(self):
        return time.monotonic() >= self.open_until

    def success(self):
        self.failures, self.open_until = 0, 0.0

    def failure(self, retry_after=None):
        self.failures += 1
        if retry_after or self.failures >= self.failures_to_open:
            self.open_until = time.monotonic() + (retry_after or self.open_for_s)


class OpenAICompatibleAdapter:
    """Groq, Gemini, Ollama and vLLM all speak this protocol, so a new vendor is a new entry in config.json."""

    def __init__(self, name, spec):
        self.name, self.timeout_s = name, spec["timeout_s"]
        self.base_url, self.key_env, self.models = spec["base_url"], spec.get("key_env"), spec["models"]

    def configured(self):
        return not self.key_env or bool(os.environ.get(self.key_env))

    def _open(self, path, body=None, timeout=None):
        headers = {"Content-Type": "application/json", "User-Agent": "internal-ops-assistant-poc/1.0"}
        if self.key_env:
            headers["Authorization"] = f"Bearer {os.environ.get(self.key_env, '')}"
        data = json.dumps(body).encode("utf-8") if body else None
        try:
            with urllib.request.urlopen(urllib.request.Request(self.base_url + path, data, headers),
                                        timeout=timeout or self.timeout_s) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            wait = error.headers.get("retry-after")
            raise ProviderError(f"HTTP {error.code}", float(wait) if wait and error.code == 429 else None) from error
        except (OSError, ValueError) as error:              # refused, timed out, or not JSON
            raise ProviderError(type(getattr(error, "reason", error)).__name__) from error

    def is_healthy(self):
        try:
            self._open("/models", timeout=2)
            return True
        except ProviderError:
            return False

    def complete(self, role, prompt):
        spec = self.models[role]
        reply = self._open("/chat/completions", {
            "model": spec["name"], "temperature": 0, "max_tokens": prompt.get("max_tokens", 700),
            "messages": [{"role": "system", "content": prompt["system"]}, {"role": "user", "content": prompt["user"]}],
            **spec.get("options", {})})
        usage, price = reply.get("usage") or {}, spec.get("usd_per_million", [0, 0])
        tokens_in, tokens_out = usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0)
        text = (reply["choices"][0]["message"].get("content") or "").strip()
        if not text:
            raise ProviderError("empty answer")
        return Completion(text, self.name, spec["name"], spec["family"], tokens_in, tokens_out,
                          (tokens_in * price[0] + tokens_out * price[1]) / 1_000_000)


class OfflineAdapter:
    """Last resort and test double: quotes the best policy sentences. No model, no network, same answer every time."""
    name, models = "offline", {"generate": {}, "rewrite": {}, "summarise": {}}

    def configured(self):
        return True

    def is_healthy(self):
        return True

    def complete(self, role, prompt):
        text = extract_answer(prompt) if role == "generate" else ""
        return Completion(text, self.name, "quoted policy text", "none")


class LLMGateway:
    def __init__(self, config):
        rules = config["llm_gateway"]
        self.roles = rules["roles"]
        self.adapters = {name: OpenAICompatibleAdapter(name, spec) for name, spec in rules["providers"].items()}
        self.adapters["offline"] = OfflineAdapter()
        self.breakers = {name: CircuitBreaker(rules["failures_to_open"], rules["open_for_s"]) for name in self.adapters}
        self.simulated_outages = set()                 # filled by the demo's "Primary model down" switch
        self.health_check_s = rules["health_check_s"]

    def complete(self, role, prompt):
        skipped = []
        for name in self.roles[role]:
            adapter, breaker = self.adapters[name], self.breakers[name]
            if role not in adapter.models or not adapter.configured():
                skipped.append(f"{name}: not set up")
                continue
            if not breaker.allows_call():
                skipped.append(f"{name}: circuit open")
                continue
            try:
                if name in self.simulated_outages:
                    raise ProviderError("outage")
                completion = adapter.complete(role, prompt)
            except ProviderError as error:
                breaker.failure(error.retry_after)
                skipped.append(f"{name}: {error}")
                continue
            breaker.success()
            completion.skipped = skipped
            return completion
        raise ProviderError(f"No provider could serve '{role}' ({'; '.join(skipped)})")

    def primary(self, role="generate"):
        """The first provider that is set up, i.e. the one a simulated outage should hit."""
        return next(name for name in self.roles[role] if self.adapters[name].configured())

    def status(self):
        def label(name, adapter):
            return adapter.models["generate"].get("name", "quoted policy text")
        return [{"provider": name, "model": label(name, adapter), "set_up": adapter.configured(),
                 "available": adapter.configured() and self.breakers[name].allows_call() and name not in self.simulated_outages}
                for name, adapter in self.adapters.items()]

    def start_health_checks(self):
        """Find a dead provider before an employee does."""
        def loop():
            while True:
                for name, adapter in self.adapters.items():
                    if adapter.configured() and not adapter.is_healthy():
                        self.breakers[name].failures = max(self.breakers[name].failures, self.breakers[name].failures_to_open - 1)
                        self.breakers[name].failure()
                time.sleep(self.health_check_s)
        threading.Thread(target=loop, daemon=True).start()
