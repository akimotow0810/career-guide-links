"""環境変数(.env)およびローカルJSONデータの読み書きユーティリティ。"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ENV_PATH = PROJECT_ROOT / ".env"
DATA_DIR = PROJECT_ROOT / "data"
CONFIG_DIR = PROJECT_ROOT / "config"
HISTORY_PATH = DATA_DIR / "posted_history.json"
TOKEN_META_PATH = DATA_DIR / "token_meta.json"
TOPICS_PATH = CONFIG_DIR / "topics.json"
OFFERS_PATH = CONFIG_DIR / "offer_queue.json"
OFFERS_EXAMPLE_PATH = CONFIG_DIR / "offer_queue.example.json"


def load_env(env_path: Path = ENV_PATH) -> dict[str, str]:
    """`.env`ファイルを読み込み、環境変数と合わせて辞書で返す。"""
    values: dict[str, str] = {}
    if env_path.exists():
        for raw_line in env_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip()
            if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
                val = val[1:-1]
            values[key] = val
    # OS環境変数（THREADS_ で始まるもの）があればそちらを優先
    merged = dict(values)
    for key, val in os.environ.items():
        if key.startswith("THREADS_") and val:
            merged[key] = val
    return merged


def update_env_value(key: str, new_value: str, env_path: Path = ENV_PATH) -> None:
    """`.env`ファイル内の指定キーの値を更新する（存在しなければ末尾に追記）。"""
    lines: list[str] = []
    found = False
    if env_path.exists():
        for raw_line in env_path.read_text(encoding="utf-8").splitlines():
            stripped = raw_line.strip()
            if stripped and not stripped.startswith("#") and "=" in stripped:
                k, _ = stripped.split("=", 1)
                if k.strip() == key:
                    lines.append(f"{key}={new_value}")
                    found = True
                    continue
            lines.append(raw_line)
    if not found:
        lines.append(f"{key}={new_value}")
    env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def is_placeholder(value: str | None) -> bool:
    """未設定（空・your-で始まる雛形値）かどうかを判定する。"""
    return not value or value.startswith("your-")


def load_json(path: Path, default: Any) -> Any:
    """JSONファイルを読み込む。存在しない場合はdefaultを返す。"""
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path: Path, data: Any) -> None:
    """JSONファイルをUTF-8で整形保存する。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def load_topics() -> dict[str, Any]:
    """ペルソナ・カテゴリ・テーマ設定（config/topics.json）を読み込む。"""
    return load_json(TOPICS_PATH, {})


def load_offers() -> list[dict[str, Any]]:
    """転職案件マスター（config/offer_queue.json）を読み込む。

    未作成の場合は雛形（offer_queue.example.json）のダミー案件を返す。
    """
    path = OFFERS_PATH if OFFERS_PATH.exists() else OFFERS_EXAMPLE_PATH
    offers = load_json(path, [])
    if not isinstance(offers, list):
        raise ValueError(f"{path.name} は配列（[...]）形式で記述してください。")
    return [o for o in offers if isinstance(o, dict) and o.get("offer_id")]


def load_history() -> dict[str, Any]:
    """投稿履歴を読み込む（欠けているキーは補完する）。"""
    history = load_json(HISTORY_PATH, {})
    history.setdefault("posts", [])
    history.setdefault("offer_last_posted", {})
    history.setdefault("recent_categories", [])
    history.setdefault("recent_morning_topics", [])
    history.setdefault("recent_night_topics", [])
    return history


def save_history(history: dict[str, Any]) -> None:
    """投稿履歴を保存する。"""
    save_json(HISTORY_PATH, history)
