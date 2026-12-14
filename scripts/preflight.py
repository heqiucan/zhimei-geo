"""Preflight check. Run from the repo root:  python scripts/preflight.py [--live] [--gen-secret]

  --gen-secret  print a strong JWT secret and exit
  --live        also make ONE tiny real call to each configured model (costs a few tokens)
"""
import secrets
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

if "--gen-secret" in sys.argv:
    print(secrets.token_urlsafe(48))
    raise SystemExit(0)

from sqlalchemy import text  # noqa: E402

from backend.app.core.config import DEFAULT_DEV_JWT_SECRET, REPO_ROOT, get_settings  # noqa: E402

problems: list[str] = []
s = get_settings()
ok = lambda m: print(f"  [ OK ] {m}")  # noqa: E731
bad = lambda m: (print(f"  [FAIL] {m}"), problems.append(m))  # noqa: E731
warn = lambda m: print(f"  [WARN] {m}")  # noqa: E731

print(f"\nEnv file: {REPO_ROOT / '.env'}  exists={ (REPO_ROOT / '.env').exists() }")
print(f"APP_ENV = {s.app_env}\n")

print("Security")
if s.app_env.lower() == "development":
    warn("APP_ENV=development (fine locally, NOT for the pilot server)")
if s.jwt_secret_key == DEFAULT_DEV_JWT_SECRET or len(s.jwt_secret_key) < 32:
    bad("JWT_SECRET_KEY is default/short. Run: python scripts/preflight.py --gen-secret")
else:
    ok("JWT secret is custom and >= 32 chars")
if s.dev_auto_login and s.app_env.lower() != "development":
    warn("DEV_AUTO_LOGIN=true is ignored outside development, but set it to false anyway")
if s.app_env.lower() == "production" and s.dev_auto_login:
    bad("DEV_AUTO_LOGIN must be false in production")
if "localhost" in s.cors_origins or "127.0.0.1" in s.cors_origins:
    if s.app_env.lower() == "production":
        warn("CORS_ORIGINS still points at localhost")

print("\nDatabase")
if s.database_url.startswith("sqlite"):
    bad("DATABASE_URL is SQLite; use PostgreSQL for a real pilot")
else:
    try:
        from backend.app.core.database import build_engine

        with build_engine(s.database_url).connect() as c:
            c.execute(text("SELECT 1"))
        ok("PostgreSQL reachable")
    except Exception as exc:  # noqa: BLE001
        bad(f"Cannot connect to database: {type(exc).__name__}: {exc}")

print("\nAI providers")
keys = {
    "deepseek": s.deepseek_api_key, "zhipu": s.zhipu_api_key, "doubao": s.doubao_api_key,
    "kimi": s.kimi_api_key, "ernie": s.ernie_api_key,
}
for name, key in keys.items():
    (ok if key else warn)(f"{name}: {'key set' if key else 'no key (platform will be skipped/failed)'}")
for tier, spec in (("fast", s.model_fast_primary), ("strong", s.model_strong_primary)):
    provider = spec.split(":", 1)[0].lower() if ":" in spec else "deepseek"
    if not keys.get(provider):
        bad(f"{tier} tier routes to '{spec}' but that provider has no API key")
    else:
        ok(f"{tier} tier -> {spec}")

if "--live" in sys.argv:
    print("\nLive call (tiny)")
    from backend.app.infra.model_gateway.gateway import ModelGatewayError, _invoke_once, _resolve_provider

    for spec in {s.model_fast_primary, s.model_strong_primary}:
        try:
            provider, model, key, base = _resolve_provider(spec)
            r = _invoke_once(provider=provider, model=model, api_key=key, base_url=base,
                             system_prompt="Reply with the single word: ok", user_prompt="ping")
            ok(f"{spec}: '{r.content[:20]}' in {r.latency_ms} ms, tokens={r.prompt_tokens}+{r.completion_tokens}")
        except ModelGatewayError as exc:
            bad(f"{spec}: {exc}")

print()
if problems:
    print(f"{len(problems)} problem(s) to fix before the pilot.")
    raise SystemExit(1)
print("Preflight passed.")
