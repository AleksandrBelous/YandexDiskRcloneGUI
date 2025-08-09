import json
import os
from pathlib import Path
from typing import List, Dict, Any


def _xdg_config_home() -> Path:
    xdg = os.environ.get("XDG_CONFIG_HOME")
    if xdg:
        return Path(xdg)
    return Path.home() / ".config"


def get_config_dir() -> Path:
    return _xdg_config_home() / "YandexDiskRcloneGUI"


def get_config_path() -> Path:
    return get_config_dir() / "config.json"


def load_pairs() -> List[Dict[str, Any]]:
    cfg_path = get_config_path()
    try:
        if not cfg_path.exists():
            return []
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
        pairs = data.get("pairs", [])
        if isinstance(pairs, list):
            return [p for p in pairs if isinstance(p, dict)]
        return []
    except Exception:
        return []


def save_pairs(pairs: List[Dict[str, Any]]) -> None:
    cfg_dir = get_config_dir()
    cfg_dir.mkdir(parents=True, exist_ok=True)
    cfg_path = get_config_path()
    data = {"pairs": pairs}
    cfg_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
