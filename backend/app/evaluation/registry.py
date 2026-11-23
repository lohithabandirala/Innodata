"""Model registry: config/models.yaml + DB-stored configurations."""
from __future__ import annotations

import os

from sqlalchemy.orm import Session

from app.core.config import load_yaml_config
from app.evaluation.providers.adapters import PROVIDERS
from app.models.entities import ModelConfiguration

PROVIDER_KEY_ENV = {
    "openai": "OPENAI_API_KEY", "gemini": "GEMINI_API_KEY", "anthropic": "ANTHROPIC_API_KEY",
    "openrouter": "OPENROUTER_API_KEY", "openai_compatible": "OPENAI_COMPATIBLE_API_KEY",
}


def sync_registry(db: Session) -> None:
    cfg = load_yaml_config("models.yaml")
    for m in cfg.get("models", []):
        mid = m.get("id") or f"{m['provider']}:{m['model_id']}"
        row = db.get(ModelConfiguration, mid)
        provider = m["provider"]
        if provider not in PROVIDERS:
            continue
        values = dict(provider=provider, model_id=m["model_id"], display_name=m.get("display_name", m["model_id"]),
                      base_url=m.get("base_url"), api_key_env=m.get("api_key_env", PROVIDER_KEY_ENV.get(provider)),
                      settings=m.get("settings", {}), is_mock=provider.startswith("mock"), enabled=m.get("enabled", True))
        if row is None:
            db.add(ModelConfiguration(id=mid, **values))
        else:
            for k, v in values.items():
                setattr(row, k, v)
    db.commit()


def key_present(row: ModelConfiguration) -> bool:
    if row.is_mock:
        return True
    env = row.api_key_env or PROVIDER_KEY_ENV.get(row.provider)
    if row.provider == "openai_compatible" and not env:
        return True
    return bool(env and os.getenv(env))


def instantiate(row: ModelConfiguration, repeat: int = 0, client=None):
    cls = PROVIDERS[row.provider]
    env = row.api_key_env or PROVIDER_KEY_ENV.get(row.provider)
    key = os.getenv(env) if env else None
    base = row.base_url
    if row.provider == "openai_compatible":
        base = base or os.getenv("OPENAI_COMPATIBLE_BASE_URL")
        key = key or "not-required"
    settings_ = dict(row.settings or {})
    settings_["repeat"] = repeat
    return cls(row.model_id, api_key=key, base_url=base, settings_=settings_, client=client)


def provider_status(db: Session) -> list[dict]:
    rows = db.query(ModelConfiguration).all()
    providers = {}
    for r in rows:
        p = providers.setdefault(r.provider, {"provider": r.provider, "configured": False, "models": [], "is_mock": r.is_mock,
                                              "key_env": r.api_key_env})
        ok = key_present(r)
        p["configured"] = p["configured"] or ok
        p["models"].append({"id": r.id, "model_id": r.model_id, "display_name": r.display_name, "ready": ok and r.enabled})
    for prov, env in PROVIDER_KEY_ENV.items():
        providers.setdefault(prov, {"provider": prov, "configured": bool(os.getenv(env)), "models": [], "is_mock": False, "key_env": env})
    return sorted(providers.values(), key=lambda p: (p["is_mock"], p["provider"]))
