"""Our own small key manager (no LiteLLM): encrypted keys, rotation, fallback, health, usage."""

from app.key_manager.adapters import PROVIDERS, ProviderInfo, get_provider
from app.key_manager.errors import AllProvidersFailed, ProviderError
from app.key_manager.manager import CallResult, KeyManager, key_health, provider_health

__all__ = [
    "PROVIDERS",
    "AllProvidersFailed",
    "CallResult",
    "KeyManager",
    "ProviderError",
    "ProviderInfo",
    "get_provider",
    "key_health",
    "provider_health",
]
