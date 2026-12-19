"""Name -> adapter factory registry, grouped by capability."""

from collections.abc import Callable

CAPABILITIES = ("realtime", "llm", "stt", "tts")


class AdapterRegistry:
    def __init__(self) -> None:
        self._factories: dict[str, dict[str, Callable]] = {c: {} for c in CAPABILITIES}

    def register(self, capability: str, name: str, factory: Callable) -> None:
        if capability not in self._factories:
            raise ValueError(f"unknown capability: {capability}")
        self._factories[capability][name] = factory

    def names(self, capability: str) -> list[str]:
        return sorted(self._factories[capability])

    def create(self, capability: str, name: str, **kwargs):
        try:
            return self._factories[capability][name](**kwargs)
        except KeyError as exc:
            raise LookupError(f"no {capability} adapter named {name!r}") from exc


registry = AdapterRegistry()
