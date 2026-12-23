"""転職案件マスターのローテーション選択とテーマ選択のロジック。"""

from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone
from typing import Any

EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def is_listed(offer: dict[str, Any]) -> bool:
    """まとめページに掲載する案件か（有効な案件。提携前でアフィリエイトURLがなくても掲載する）。"""
    return bool(offer.get("active", True) and offer.get("offer_id") and offer.get("service_name"))


def is_postable(offer: dict[str, Any]) -> bool:
    """投稿候補にできる案件か（有効・公式URLあり）。"""
    return bool(offer.get("active", True) and offer.get("affiliate_url") and offer.get("offer_id"))


def _last_posted(offer_id: str, history: dict[str, Any]) -> datetime:
    raw = history.get("offer_last_posted", {}).get(offer_id)
    return datetime.fromisoformat(raw) if raw else EPOCH


def select_offer(
    offers: list[dict[str, Any]],
    history: dict[str, Any],
    *,
    cooldown_days: int = 7,
    requested_offer_id: str | None = None,
    now: datetime | None = None,
    rng: random.Random | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """直近N日に投稿した案件を避け、カテゴリも連続しないように案件を1件選ぶ。

    すべての案件がクールダウン中の場合は、最も前に投稿した案件を選ぶ（cooldown_relaxed=True）。
    """
    rng = rng or random.Random()
    now = now or datetime.now(timezone.utc)
    candidates = [o for o in offers if is_postable(o)]
    if not candidates:
        raise ValueError("投稿できる案件がありません（active=true かつ affiliate_url のある案件を登録してください）。")

    if requested_offer_id:
        for offer in candidates:
            if offer["offer_id"] == requested_offer_id:
                return offer, {"reason": "指定された案件", "cooldown_relaxed": False}
        raise ValueError(f"offer_id '{requested_offer_id}' は有効な案件として登録されていません。")

    cutoff = now - timedelta(days=cooldown_days)
    eligible = [o for o in candidates if _last_posted(o["offer_id"], history) < cutoff]
    relaxed = not eligible
    pool = eligible or candidates

    # 案件が少なく全件クールダウン中のときは、カテゴリより「間隔が空いている順」を優先する
    # （カテゴリの連続回避を効かせると、別カテゴリの1件だけが1日おきに出てしまうため）
    if not relaxed:
        recent_cats = history.get("recent_categories", [])
        last_cat = recent_cats[-1] if recent_cats else None
        pool = [o for o in pool if o.get("category_id") != last_cat] or pool

    oldest = min(_last_posted(o["offer_id"], history) for o in pool)
    finalists = [o for o in pool if _last_posted(o["offer_id"], history) == oldest]
    chosen = rng.choice(finalists)
    return chosen, {
        "reason": "直近の投稿から最も間隔が空いている案件",
        "cooldown_days": cooldown_days,
        "cooldown_relaxed": relaxed,
        "eligible_count": len(eligible),
        "active_count": len(candidates),
    }


def pick_topic(
    topics: list[str],
    recent: list[str],
    *,
    cooldown_count: int = 6,
    rng: random.Random | None = None,
) -> str:
    """直近 cooldown_count 回に使ったテーマを避けてテーマを1件選ぶ。

    全テーマが直近に使われている場合は、最後に使ってから最も間隔が空いているテーマを選ぶ。
    """
    if not topics:
        raise ValueError("テーマが設定されていません。")
    rng = rng or random.Random()
    blocked = set(recent[-cooldown_count:]) if cooldown_count > 0 else set()
    pool = [t for t in topics if t not in blocked]
    if pool:
        return rng.choice(pool)
    last_used = {t: i for i, t in enumerate(recent)}
    return min(topics, key=lambda t: last_used.get(t, -1))


def find_category(categories: list[dict[str, Any]], category_id: str) -> dict[str, Any]:
    for cat in categories:
        if cat.get("id") == category_id:
            return cat
    return {"id": category_id, "label": category_id, "worry_topics": []}
