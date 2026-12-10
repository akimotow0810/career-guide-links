"""Meta公式 Threads API クライアント（投稿・トークン管理）と投稿文の安全バリデーション。"""

from __future__ import annotations

import json
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable

from env_utils import TOKEN_META_PATH, load_json, save_json, update_env_value

THREADS_API_BASE = "https://graph.threads.net"
THREADS_API_VERSION = "v1.0"
# Threadsの上限は500文字。絵文字等の数え方の差を見込んで480文字を既定の上限にする
API_MAX_TEXT_LENGTH = 500
DEFAULT_MAX_CHARS = 480
# トークンは60日有効・発行24時間後から更新可能。余裕を持って30日経過で自動更新する
REFRESH_INTERVAL_DAYS = 30
MIN_AGE_HOURS_FOR_REFRESH = 24

PR_TAGS = ("PR", "広告")
URL_PATTERN = re.compile(r"(https?://|www\.)", re.IGNORECASE)


class ThreadsAPIError(RuntimeError):
    """Threads API呼び出し時のエラー。"""


class PostValidationError(ValueError):
    """投稿文が規約・安全ガードに違反している場合のエラー（違反理由をすべて含む）。"""

    def __init__(self, problems: list[str]):
        self.problems = problems
        super().__init__("投稿をブロックしました：\n- " + "\n- ".join(problems))


# --------------------------------------------------------------------------
# 投稿文バリデーション
# --------------------------------------------------------------------------


def _normalize(text: str) -> str:
    """全角・半角や大文字小文字の揺れを吸収して比較するための正規化。"""
    return unicodedata.normalize("NFKC", text).lower()


def find_ng_words(text: str, words: Iterable[str]) -> list[str]:
    """本文に含まれるNGワードを返す（NFKC正規化・大文字小文字無視）。"""
    normalized = _normalize(text)
    hits: list[str] = []
    for word in words:
        word = str(word).strip()
        if word and _normalize(word) in normalized and word not in hits:
            hits.append(word)
    return hits


def validate_post_text(
    text: str,
    post_type: str,
    *,
    ng_words_cfg: dict[str, list[str]] | None = None,
    offer: dict[str, Any] | None = None,
    used_offer_ids: Iterable[str] = (),
    max_chars: int = DEFAULT_MAX_CHARS,
) -> str:
    """投稿文を検証し、問題があれば PostValidationError で投稿をブロックする。

    post_type:
      - "empathy": 朝の共感ポスト（リンクなし・共通NGワードのみ検査）
      - "offer"  : 夜の案件紹介メイン投稿（冒頭PR必須・URL禁止・広告NG/案件NG/虚偽体験談を検査）
      - "reply"  : 返信コメント（冒頭PR必須・URL可・広告NG/案件NGを検査）
    """
    if post_type not in ("empathy", "offer", "reply"):
        raise ValueError(f"未知の投稿種別です: {post_type}")

    cleaned = text.strip()
    if not cleaned:
        raise PostValidationError(["投稿本文が空です。"])

    ng_words_cfg = ng_words_cfg or {}
    problems: list[str] = []
    limit = min(int(max_chars), API_MAX_TEXT_LENGTH)
    if len(cleaned) > limit:
        problems.append(f"本文が{len(cleaned)}文字あります。{limit}文字以内に収めてください。")

    is_ad = post_type in ("offer", "reply")
    pr_required = bool(offer.get("pr_required", True)) if offer else True
    if is_ad and pr_required:
        first_line = cleaned.splitlines()[0]
        if not any(tag in first_line for tag in PR_TAGS):
            problems.append("1行目（冒頭）に「PR」または「広告」の表記がありません（ステマ規制）。")

    if post_type in ("empathy", "offer") and URL_PATTERN.search(cleaned):
        problems.append("メイン投稿にURLが含まれています。リンクは返信コメント側にだけ載せてください。")

    ng_hits = find_ng_words(cleaned, ng_words_cfg.get("common", []))
    if is_ad:
        ng_hits += find_ng_words(cleaned, ng_words_cfg.get("ad_only", []))
        if offer:
            ng_hits += find_ng_words(cleaned, offer.get("ng_words", []))
    ng_hits = list(dict.fromkeys(ng_hits))
    if ng_hits:
        problems.append(
            "誇大・断定表現（NGワード）が含まれています: " + "、".join(f"「{w}」" for w in ng_hits)
        )

    if post_type == "offer" and offer and offer.get("offer_id") not in set(used_offer_ids):
        fake_hits = find_ng_words(cleaned, ng_words_cfg.get("fake_experience_phrases", []))
        if fake_hits:
            problems.append(
                "利用実績が登録されていないサービスに体験談風の表現があります: "
                + "、".join(f"「{w}」" for w in fake_hits)
                + "（公開されている特徴・向いている人の条件として書き直してください）"
            )

    if problems:
        raise PostValidationError(problems)
    return cleaned


# --------------------------------------------------------------------------
# Threads API
# --------------------------------------------------------------------------


def _request_json(
    method: str,
    url: str,
    *,
    params: dict[str, str] | None = None,
    form_data: dict[str, str] | None = None,
) -> dict[str, Any]:
    """JSONレスポンスを返すHTTPリクエストを実行する。"""
    if params:
        sep = "&" if "?" in url else "?"
        url = f"{url}{sep}{urllib.parse.urlencode(params)}"

    data_bytes = None
    headers = {"Accept": "application/json", "User-Agent": "threads-career-autopost/1.0"}
    if form_data is not None:
        data_bytes = urllib.parse.urlencode(form_data).encode("utf-8")
        headers["Content-Type"] = "application/x-www-form-urlencoded"

    req = urllib.request.Request(url, data=data_bytes, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise ThreadsAPIError(f"Threads APIエラー (HTTP {exc.code}): {body}") from exc
    except urllib.error.URLError as exc:
        raise ThreadsAPIError(f"Threads APIへの接続に失敗しました: {exc}") from exc


def get_me(access_token: str) -> dict[str, Any]:
    """アクセストークンに紐づくThreadsユーザー情報（id, username）を取得する。"""
    return _request_json(
        "GET",
        f"{THREADS_API_BASE}/{THREADS_API_VERSION}/me",
        params={"fields": "id,username", "access_token": access_token},
    )


def _save_token(new_token: str, expires_in: int) -> None:
    now = datetime.now(timezone.utc)
    update_env_value("THREADS_ACCESS_TOKEN", new_token)
    save_json(
        TOKEN_META_PATH,
        {
            "updated_at": now.isoformat(),
            "expires_at": (now + timedelta(seconds=expires_in)).isoformat(),
            "expires_in": expires_in,
        },
    )


def exchange_short_to_long_token(short_lived_token: str, app_secret: str) -> dict[str, Any]:
    """短期トークン（1時間）を長期トークン（60日）に交換し、.envへ保存する。"""
    if not app_secret or app_secret.startswith("your-"):
        raise ThreadsAPIError("THREADS_APP_SECRET が未設定です。.env を確認してください。")
    result = _request_json(
        "GET",
        f"{THREADS_API_BASE}/access_token",
        params={
            "grant_type": "th_exchange_token",
            "client_secret": app_secret,
            "access_token": short_lived_token,
        },
    )
    new_token = result.get("access_token")
    if not new_token:
        raise ThreadsAPIError(f"長期トークンの取得に失敗しました: {result}")
    _save_token(new_token, int(result.get("expires_in", 5184000)))
    return result


def mark_token_issued_now() -> None:
    """ユーザートークン生成ツールで長期トークンを発行した直後に、発行日時を記録する。"""
    save_json(
        TOKEN_META_PATH,
        {
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "expires_at": (datetime.now(timezone.utc) + timedelta(days=60)).isoformat(),
            "expires_in": 5184000,
            "note": "トークン生成ツールで発行（発行日時を記録）",
        },
    )


def refresh_long_lived_token(access_token: str, force: bool = False) -> dict[str, Any]:
    """長期トークンが更新時期（30日経過）に達していれば自動でリフレッシュする。"""
    meta = load_json(TOKEN_META_PATH, {})
    now = datetime.now(timezone.utc)

    if not force and meta.get("updated_at"):
        age = now - datetime.fromisoformat(meta["updated_at"])
        if age < timedelta(hours=MIN_AGE_HOURS_FOR_REFRESH):
            return {"refreshed": False, "reason": "発行から24時間未満のため更新不要"}
        if age < timedelta(days=REFRESH_INTERVAL_DAYS):
            return {
                "refreshed": False,
                "reason": f"前回更新から{age.days}日目のため更新不要（{REFRESH_INTERVAL_DAYS}日ごとに自動更新）",
            }

    result = _request_json(
        "GET",
        f"{THREADS_API_BASE}/refresh_access_token",
        params={"grant_type": "th_refresh_token", "access_token": access_token},
    )
    new_token = result.get("access_token")
    if not new_token:
        raise ThreadsAPIError(f"トークンのリフレッシュに失敗しました: {result}")
    expires_in = int(result.get("expires_in", 5184000))
    _save_token(new_token, expires_in)
    return {"refreshed": True, "access_token": new_token, "expires_in": expires_in}


def publish_post(
    *,
    user_id: str,
    access_token: str,
    text: str,
    reply_to_id: str | None = None,
) -> dict[str, Any]:
    """Threads APIの2段階プロセス（コンテナ作成→公開）でテキスト投稿（または返信）を実行する。"""
    form_data: dict[str, str] = {
        "media_type": "TEXT",
        "text": text,
        "access_token": access_token,
    }
    if reply_to_id:
        form_data["reply_to_id"] = str(reply_to_id)

    container = _request_json(
        "POST",
        f"{THREADS_API_BASE}/{THREADS_API_VERSION}/{user_id}/threads",
        form_data=form_data,
    )
    creation_id = container.get("id")
    if not creation_id:
        raise ThreadsAPIError(f"コンテナの作成に失敗しました: {container}")

    time.sleep(2)
    published = _request_json(
        "POST",
        f"{THREADS_API_BASE}/{THREADS_API_VERSION}/{user_id}/threads_publish",
        form_data={"creation_id": creation_id, "access_token": access_token},
    )
    return {
        "creation_id": creation_id,
        "post_id": published.get("id"),
        "reply_to_id": reply_to_id,
    }
