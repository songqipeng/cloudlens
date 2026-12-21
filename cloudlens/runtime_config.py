"""Configuration shared by local CLI and API entry points."""

import os
from pathlib import Path


def load_environment(root: Path):
    """Process variables win, followed by project overrides, project defaults and user defaults."""
    for path in (root / ".env.local", root / ".env", Path.home() / ".cloudlens" / ".env"):
        if not path.is_file():
            continue
        for raw in path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key, value = key.strip(), value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
                value = value[1:-1]
            if key:
                os.environ.setdefault(key, value)


def mysql_config(**overrides):
    """Resolve explicit options, CLOUDLENS_DATABASE__ variables and legacy MYSQL_ aliases."""

    def option(key, default):
        if overrides.get(key) is not None:
            return overrides[key]
        name = "MYSQL_" + key.upper()
        nested = "POOL_SIZE" if key == "pool_size" else name
        return os.getenv("CLOUDLENS_DATABASE__" + nested, os.getenv(name, default))

    return {
        "host": option("host", "localhost"),
        "port": int(option("port", 3306)),
        "user": option("user", "cloudlens"),
        "password": option("password", ""),
        "database": option("database", "cloudlens"),
        "charset": option("charset", "utf8mb4"),
        "collation": option("collation", "utf8mb4_unicode_ci"),
        "pool_size": int(option("pool_size", 20)),
        "ssl_disabled": str(option("ssl_disabled", True)).lower() in ("true", "1", "yes"),
        "pool_reset_session": str(option("pool_reset_session", True)).lower() in ("true", "1", "yes"),
    }


def billing_ttl() -> int:
    return int(os.getenv("CLOUDLENS_CACHE__BILL_TTL", "86400"))
