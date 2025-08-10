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


def _load_json() -> Dict[str, Any]:
    cfg_path = get_config_path()
    try:
        if not cfg_path.exists():
            return {}
        return json.loads(cfg_path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_json(data: Dict[str, Any]) -> None:
    cfg_dir = get_config_dir()
    cfg_dir.mkdir(parents=True, exist_ok=True)
    cfg_path = get_config_path()
    cfg_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def load_pairs() -> List[Dict[str, Any]]:
    """Загружает пары с улучшенной обработкой ошибок"""
    try:
        data = _load_json()
        pairs = data.get("pairs", [])
        
        if not isinstance(pairs, list):
            return []
        
        # Фильтруем только валидные пары
        valid_pairs = []
        for i, pair in enumerate(pairs):
            if not isinstance(pair, dict):
                continue
            
            # Проверяем обязательные поля
            if "remote" not in pair or "local_path" not in pair:
                continue
            
            # Проверяем типы полей
            if not isinstance(pair["remote"], str) or not isinstance(pair["local_path"], str):
                continue
            
            # Проверяем опциональные поля
            if "remote_path" in pair and not isinstance(pair["remote_path"], str):
                pair["remote_path"] = ""
            if "preview_completed" in pair and not isinstance(pair["preview_completed"], bool):
                pair["preview_completed"] = False
            if "init_completed" in pair and not isinstance(pair["init_completed"], bool):
                pair["init_completed"] = False
            if "first_sync_completed" in pair and not isinstance(pair["first_sync_completed"], bool):
                pair["first_sync_completed"] = False
            
            valid_pairs.append(pair)
        
        return valid_pairs
        
    except Exception as e:
        # В случае ошибки возвращаем пустой список
        return []


def save_pairs(pairs: List[Dict[str, Any]]) -> None:
    """Сохраняет пары с валидацией входных данных"""
    # Валидация входных данных
    if not isinstance(pairs, list):
        raise ValueError("pairs must be a list")
    
    # Проверка структуры каждой пары
    for i, pair in enumerate(pairs):
        if not isinstance(pair, dict):
            raise ValueError(f"pair at index {i} must be a dictionary")
        
        # Проверка обязательных полей
        required_fields = ["remote", "local_path"]
        for field in required_fields:
            if field not in pair:
                raise ValueError(f"pair at index {i} missing required field: {field}")
            if not isinstance(pair[field], str):
                raise ValueError(f"pair at index {i} field {field} must be a string")
        
        # Проверка опциональных полей
        optional_fields = ["remote_path", "preview_completed", "init_completed", "first_sync_completed"]
        for field in optional_fields:
            if field in pair:
                if field == "remote_path" and not isinstance(pair[field], str):
                    raise ValueError(f"pair at index {i} field {field} must be a string")
                elif field in ["preview_completed", "init_completed", "first_sync_completed"] and not isinstance(pair[field], bool):
                    raise ValueError(f"pair at index {i} field {field} must be a boolean")
    
    # Сохранение с валидацией
    data = _load_json()
    data["pairs"] = pairs
    _save_json(data)


def load_settings() -> Dict[str, Any]:
    data = _load_json()
    s = data.get("settings", {})
    return s if isinstance(s, dict) else {}


def save_settings(settings: Dict[str, Any]) -> None:
    data = _load_json()
    data["settings"] = settings
    _save_json(data)
