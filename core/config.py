"""Configuration loading and deterministic config hashing."""

import hashlib
import json
from pathlib import Path
from typing import Any, Dict

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = PROJECT_ROOT / "config"
DATA_DIR = PROJECT_ROOT / "data"
LOGS_DIR = PROJECT_ROOT / "logs"


def load_json(path: Path) -> Dict[str, Any]:
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def load_pool(path: Path = None) -> Dict[str, Any]:
    return load_json(path or (CONFIG_DIR / "pool.json"))


def load_strategy(path: Path = None) -> Dict[str, Any]:
    return load_json(path or (CONFIG_DIR / "strategy.json"))


def load_local(path: Path = None) -> Dict[str, Any]:
    target = path or (CONFIG_DIR / "local.json")
    if target.is_file():
        return load_json(target)
    return load_json(CONFIG_DIR / "local.example.json")


def config_hash(pool: Dict[str, Any], strategy: Dict[str, Any]) -> str:
    payload = json.dumps({"pool": pool, "strategy": strategy}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def primary_funds(pool: Dict[str, Any]) -> list:
    """Flatten primary funds from pool tracks with track metadata attached."""
    result = []
    for track in pool.get("tracks", []):
        p = dict(track["primary"])
        p["track_id"] = track["track_id"]
        p["track_name"] = track["track_name"]
        p["asset_class"] = track["asset_class"]
        p["index_thscode"] = track.get("index_thscode")
        for opt_key in ("buy_bias_override", "strong_bias_override", "rebalance_bias_override"):
            if opt_key in track and track[opt_key] is not None:
                p[opt_key] = track[opt_key]
        if track.get("backups"):
            p["backups"] = [dict(b) for b in track["backups"]]
        result.append(p)
    return result
