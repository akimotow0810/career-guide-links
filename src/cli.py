"""転職アフィリエイト × Threads自動投稿 ＋ GitHub Pages比較まとめ自動更新 統合CLI。

定期実行から呼ぶコマンドは、すべて可変文字列を含まない固定コマンドにしている。
  朝: pick-morning-topic → (data/morning_draft.txt を作成) → post --post-type empathy --from-topic --text-file data/morning_draft.txt
  夜: pick-offer        → (data/night_draft.txt を作成)   → post --post-type offer --from-offer --text-file data/night_draft.txt --reply-link
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

# UTF-8で標準出力を出す（Windows環境での文字化け防止）
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

from env_utils import (  # noqa: E402
    DATA_DIR,
    ENV_PATH,
    OFFERS_PATH,
    PROJECT_ROOT,
    is_placeholder,
    load_env,
    load_history,
    load_json,
    load_offers,
    load_topics,
    save_history,
    save_json,
    update_env_value,
)
from link_page_builder import build_link_page, git_publish_docs  # noqa: E402
from offers import find_category, is_listed, is_postable, pick_topic, select_offer  # noqa: E402
from threads_client import (  # noqa: E402
    PostValidationError,
    exchange_short_to_long_token,
    get_me,
    mark_token_issued_now,
    publish_post,
    refresh_long_lived_token,
    validate_post_text,
)

LAST_MORNING_TOPIC_PATH = DATA_DIR / "last_morning_topic.json"
LAST_OFFER_PATH = DATA_DIR / "last_offer.json"
REPLY_FOOTER = "▼まとめリンクは返信欄（リプ欄）に載せています👇"
FOOTER_HINTS = ("返信欄", "リプ欄")


def _print_json(data: Any) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


def _resolve_path(raw: str) -> Path:
    path = Path(raw)
    return path if path.is_absolute() else PROJECT_ROOT / path


def _validation_kwargs(topics: dict[str, Any], offer: dict[str, Any] | None = None) -> dict[str, Any]:
    persona = topics.get("persona", {})
    return {
        "ng_words_cfg": topics.get("ng_words", {}),
        "offer": offer,
        "used_offer_ids": persona.get("used_offer_ids", []),
        "max_chars": int(persona.get("max_chars", 480)),
    }


def _public_offer(offer: dict[str, Any]) -> dict[str, Any]:
    """下書き作成用に渡す案件情報（文章生成に必要な項目だけ）。"""
    keys = (
        "offer_id",
        "service_name",
        "category_id",
        "category_label",
        "age_groups",
        "target_audience",
        "strengths",
        "cautions",
        "ng_words",
        "allow_sns_direct_link",
        "lp_anchor_id",
        "is_dummy",
    )
    return {k: offer.get(k) for k in keys if k in offer}


def _site_anchor_url(site_url: str, offer: dict[str, Any]) -> str:
    anchor = offer.get("lp_anchor_id") or offer["offer_id"].replace(":", "-")
    return f"{site_url.rstrip('/')}/#{anchor}"


# --------------------------------------------------------------------------
# 診断・トークン
# --------------------------------------------------------------------------


def cmd_doctor(_args: argparse.Namespace) -> int:
    """設定ファイル・案件マスター・Threads接続を診断する。"""
    env = load_env()
    topics = load_topics()
    offers = load_offers()
    token = env.get("THREADS_ACCESS_TOKEN", "")
    persona = topics.get("persona", {})
    site_url = topics.get("site", {}).get("url", "")

    warnings: list[str] = []
    errors: list[str] = []
    if not ENV_PATH.exists():
        errors.append(".env がありません（.env.example をコピーして作成してください）")
    if is_placeholder(token):
        errors.append("THREADS_ACCESS_TOKEN が未設定です")
    if not OFFERS_PATH.exists():
        warnings.append("config/offer_queue.json が未作成のため、雛形のダミー案件で動作しています")
    postable = [o for o in offers if is_postable(o)]
    dummies = [o["offer_id"] for o in postable if o.get("is_dummy")]
    if dummies:
        warnings.append(f"ダミー案件が{len(dummies)}件あります（本番投稿・公開pushはブロックされます）")
    pending = [o for o in offers if is_listed(o) and not is_postable(o) and not o.get("is_dummy")]
    if pending:
        warnings.append(f"提携前（アフィリエイトURL未設定）の案件が{len(pending)}件あります（まとめページには掲載、投稿はしません）")
    if not postable:
        if pending:
            warnings.append("投稿できる案件がまだありません（提携が承認されたら affiliate_url を設定してください。夜の投稿はそれまで止まります）")
        else:
            errors.append("投稿できる案件がありません")
    if "【要設定】" in persona.get("name", "") or "your_career_account" in persona.get("threads_handle", ""):
        warnings.append("config/topics.json の persona（表示名・Threadsハンドル）が未設定です")
    if not persona.get("real_experience_notes"):
        warnings.append("persona.real_experience_notes が空です（投稿文で個人の転職体験には触れない設定になります）")
    if not site_url:
        errors.append("config/topics.json の site.url が未設定です")

    report: dict[str, Any] = {
        "env_file_exists": ENV_PATH.exists(),
        "threads_access_token": "未設定" if is_placeholder(token) else "設定済み",
        "threads_user_id": "設定済み" if env.get("THREADS_USER_ID") else "未設定（自動取得します）",
        "site_url": site_url,
        "offers_total": len(offers),
        "offers_postable": len(postable),
        "dummy_offers": dummies,
        "git_initialized": (PROJECT_ROOT / ".git").exists(),
    }
    if not is_placeholder(token):
        try:
            me = get_me(token)
            report["threads_account"] = me
            if not env.get("THREADS_USER_ID") and me.get("id"):
                update_env_value("THREADS_USER_ID", str(me["id"]))
                report["threads_user_id_saved"] = True
        except Exception as exc:  # noqa: BLE001
            errors.append(f"Threads接続エラー: {exc}")

    report["warnings"] = warnings
    report["errors"] = errors
    report["ready"] = not errors
    _print_json(report)
    return 0 if report["ready"] else 1


def cmd_init_token(args: argparse.Namespace) -> int:
    """トークンの初期設定。--mark-issued は生成ツールで発行した長期トークンの発行日時を記録する。"""
    env = load_env()
    token = env.get("THREADS_ACCESS_TOKEN", "")
    if is_placeholder(token):
        raise SystemExit("THREADS_ACCESS_TOKEN が未設定です。.env を確認してください。")

    if args.mark_issued:
        mark_token_issued_now()
        long_token = token
        message = "長期トークンの発行日時を記録しました（30日経過で自動更新されます）。"
    else:
        exchanged = exchange_short_to_long_token(token, env.get("THREADS_APP_SECRET", ""))
        long_token = exchanged["access_token"]
        message = "短期トークンを長期トークン（60日有効）に交換して .env に保存しました。"

    me = get_me(long_token)
    if me.get("id"):
        update_env_value("THREADS_USER_ID", str(me["id"]))
    _print_json({"status": "ok", "message": message, "threads_user": me})
    return 0


def cmd_refresh_token(args: argparse.Namespace) -> int:
    env = load_env()
    token = env.get("THREADS_ACCESS_TOKEN", "")
    if is_placeholder(token):
        raise SystemExit("THREADS_ACCESS_TOKEN が未設定です。.env を確認してください。")
    result = refresh_long_lived_token(token, force=args.force)
    _print_json({k: v for k, v in result.items() if k != "access_token"})
    return 0


# --------------------------------------------------------------------------
# テーマ・案件の取得
# --------------------------------------------------------------------------


def cmd_pick_morning_topic(_args: argparse.Namespace) -> int:
    """直近と被らない朝の共感テーマを1件選び、data/last_morning_topic.json に保存する。"""
    topics = load_topics()
    history = load_history()
    cooldown = int(topics.get("rotation", {}).get("topic_cooldown_count", 6))
    chosen = pick_topic(
        topics.get("morning_empathy_topics", []),
        history["recent_morning_topics"],
        cooldown_count=cooldown,
    )
    persona = topics.get("persona", {})
    payload = {
        "post_type": "empathy",
        "topic": chosen,
        "persona": {
            "tone": persona.get("tone", ""),
            "real_experience_notes": persona.get("real_experience_notes", []),
            "embellishment_policy": persona.get("embellishment_policy", {}),
            "max_chars": persona.get("max_chars", 480),
        },
        "draft_path": "data/morning_draft.txt",
        "rules": [
            "リンク・URL・サービス名は入れない（共感・気づきだけの投稿）",
            "200〜350文字程度、最大でも max_chars 以内",
            "体験談は real_experience_notes の骨格に沿い、embellishment_policy の範囲で描写を膨らませてよい",
            "NGワード（config/topics.json の ng_words.common）を使わない",
        ],
    }
    save_json(LAST_MORNING_TOPIC_PATH, payload)
    _print_json(payload)
    return 0


def cmd_pick_offer(args: argparse.Namespace) -> int:
    """ローテーションに沿って夜に紹介する案件と悩みテーマを選び、data/last_offer.json に保存する。"""
    topics = load_topics()
    history = load_history()
    rotation = topics.get("rotation", {})
    offer, info = select_offer(
        load_offers(),
        history,
        cooldown_days=int(rotation.get("offer_cooldown_days", 7)),
        requested_offer_id=args.offer_id,
    )
    category = find_category(topics.get("categories", []), str(offer.get("category_id")))
    worry = pick_topic(
        category.get("worry_topics") or [category.get("label", "転職の悩み")],
        history["recent_night_topics"],
        cooldown_count=int(rotation.get("night_topic_cooldown_count", rotation.get("topic_cooldown_count", 6))),
    )
    persona = topics.get("persona", {})
    site_url = topics.get("site", {}).get("url", "")
    payload = {
        "post_type": "offer",
        "worry_topic": worry,
        "offer": _public_offer(offer),
        "selection": info,
        "reply_link_target": (
            "affiliate_url（SNS直リンク許可案件）"
            if offer.get("allow_sns_direct_link")
            else _site_anchor_url(site_url, offer)
        ),
        "persona": {
            "tone": persona.get("tone", ""),
            "real_experience_notes": persona.get("real_experience_notes", []),
            "embellishment_policy": persona.get("embellishment_policy", {}),
            "used_offer_ids": persona.get("used_offer_ids", []),
            "max_chars": persona.get("max_chars", 480),
        },
        "draft_path": "data/night_draft.txt",
        "rules": [
            "1行目の先頭に必ず「PR｜」を付ける",
            "URLは書かない（リンクは返信コメントに自動投稿される）",
            "末尾の「▼まとめリンクは返信欄…」は自動で付くので書かなくてよい",
            "本文は400文字以内（末尾の案内行を足しても max_chars 以内に収める）",
            "offer の strengths / target_audience / cautions に書かれた公開情報だけで説明する",
            "used_offer_ids に含まれない案件について『使ってみた』等の体験談を書かない",
            "自分の体験談は real_experience_notes の骨格に沿い、embellishment_policy の範囲でのみ脚色する",
            "NGワード（共通・広告・案件ごとの ng_words）を使わない",
        ],
    }
    save_json(LAST_OFFER_PATH, {**payload, "offer_id": offer["offer_id"]})
    _print_json(payload)
    return 0


# --------------------------------------------------------------------------
# サイト生成
# --------------------------------------------------------------------------


def _dummy_guard(allow_dummy: bool) -> None:
    dummies = [o["offer_id"] for o in load_offers() if is_listed(o) and o.get("is_dummy")]
    if dummies and not allow_dummy:
        raise SystemExit(
            "ダミー案件が含まれているため公開pushを中止しました: "
            + ", ".join(dummies)
            + "（本物の案件に差し替えるか、確認用に --allow-dummy を付けてください）"
        )


def cmd_build_site(args: argparse.Namespace) -> int:
    output: dict[str, Any] = {"build": build_link_page()}
    if args.push:
        _dummy_guard(args.allow_dummy)
        output["git"] = git_publish_docs()
    _print_json(output)
    return 0


# --------------------------------------------------------------------------
# 投稿
# --------------------------------------------------------------------------


def _with_footer(text: str) -> str:
    stripped = text.strip()
    if any(h in stripped for h in FOOTER_HINTS):
        return stripped
    return f"{stripped}\n\n{REPLY_FOOTER}"


def _build_reply_text(offer: dict[str, Any], site_url: str) -> str:
    """返信コメント（PR表記＋まとめページURL、または直リンク許可案件の公式URL）を作る。"""
    if offer.get("allow_sns_direct_link"):
        url = str(offer["affiliate_url"])
        return f"PR｜{offer['service_name']}の公式サイトはこちら👇\n{url}"
    url = _site_anchor_url(site_url, offer)
    return (
        f"PR｜{offer['service_name']}の特徴と、悩み別・年代別の比較はこちらにまとめています👇\n{url}"
    )


def _check_reply_url(reply: str, offer: dict[str, Any], site_url: str) -> None:
    """返信コメントのURLが許可された宛先（まとめページ or 直リンク許可案件）か確認する。"""
    allowed_hosts = {urlparse(site_url).netloc}
    if offer.get("allow_sns_direct_link"):
        allowed_hosts.add(urlparse(str(offer["affiliate_url"])).netloc)
    for token in reply.split():
        if token.startswith(("http://", "https://")):
            host = urlparse(token).netloc
            if host not in allowed_hosts:
                raise PostValidationError(
                    [f"返信コメントに許可されていないURLがあります: {host}（SNS直リンク不可の案件はまとめページ経由にしてください）"]
                )


def _load_text(args: argparse.Namespace) -> str:
    if not args.text_file:
        raise SystemExit("--text-file を指定してください（投稿文はUTF-8ファイルで渡します）。")
    path = _resolve_path(args.text_file)
    if not path.exists():
        raise SystemExit(f"下書きファイルがありません: {path}")
    return path.read_text(encoding="utf-8-sig")


def cmd_post(args: argparse.Namespace) -> int:
    """検証 → Threads投稿 → 返信コメントでリンク → 履歴保存 → まとめページ更新・push。"""
    topics = load_topics()
    site_url = topics.get("site", {}).get("url", "")
    raw_text = _load_text(args)

    offer: dict[str, Any] | None = None
    topic_value = ""
    worry_value = ""
    if args.post_type == "offer":
        if not args.from_offer:
            raise SystemExit("案件紹介投稿は --from-offer（直前の pick-offer の結果）が必要です。")
        saved = load_json(LAST_OFFER_PATH, {})
        offer_id = saved.get("offer_id")
        offer = next((o for o in load_offers() if o.get("offer_id") == offer_id), None)
        if not offer or not is_postable(offer):
            raise SystemExit(f"pick-offer で選んだ案件 '{offer_id}' が見つからないか無効です。先に pick-offer を実行してください。")
        worry_value = str(saved.get("worry_topic") or "")
        if args.reply_link:
            raw_text = _with_footer(raw_text)
    elif args.from_topic:
        topic_value = str(load_json(LAST_MORNING_TOPIC_PATH, {}).get("topic") or "")

    reply_body: str | None = None
    try:
        text = validate_post_text(raw_text, args.post_type, **_validation_kwargs(topics, offer))
        if offer and args.reply_link:
            reply_body = validate_post_text(
                _build_reply_text(offer, site_url), "reply", **_validation_kwargs(topics, offer)
            )
            _check_reply_url(reply_body, offer, site_url)
    except PostValidationError as exc:
        _print_json({"status": "blocked", "problems": exc.problems})
        return 2

    preview = {
        "post_type": args.post_type,
        "char_count": len(text),
        "text": text,
        "reply_text": reply_body,
        "offer_id": offer.get("offer_id") if offer else None,
        "topic": topic_value or worry_value or None,
    }
    if args.dry_run:
        _print_json({"status": "dry_run_ok", **preview})
        return 0

    # 定期実行の二重起動・再試行による連投を防ぐ（同じ種別は6時間以内に1回まで）
    if not args.force:
        recent_same = [
            p
            for p in load_history()["posts"]
            if p.get("post_type") == args.post_type
            and (datetime.now(timezone.utc) - datetime.fromisoformat(p["posted_at"])) < timedelta(hours=6)
        ]
        if recent_same:
            _print_json(
                {
                    "status": "skipped",
                    "reason": f"6時間以内に同じ種別（{args.post_type}）の投稿済みのため連投を防止しました（--force で解除）",
                    "last_post_id": recent_same[-1].get("post_id"),
                }
            )
            return 3

    if offer and offer.get("is_dummy"):
        _print_json(
            {
                "status": "blocked",
                "problems": ["ダミー案件は本番投稿できません。config/offer_queue.json を本物の案件に差し替えてください。"],
            }
        )
        return 2

    env = load_env()
    token = env.get("THREADS_ACCESS_TOKEN", "")
    if is_placeholder(token):
        raise SystemExit("THREADS_ACCESS_TOKEN が未設定です。.env を確認してください。")

    refresh_result = refresh_long_lived_token(token, force=False)
    if refresh_result.get("refreshed") and refresh_result.get("access_token"):
        token = refresh_result["access_token"]

    user_id = env.get("THREADS_USER_ID", "")
    if not user_id:
        user_id = str(get_me(token)["id"])
        update_env_value("THREADS_USER_ID", user_id)

    published = publish_post(user_id=user_id, access_token=token, text=text)

    reply_published = None
    reply_error = None
    if reply_body and published.get("post_id"):
        time.sleep(5)
        try:
            reply_published = publish_post(
                user_id=user_id,
                access_token=token,
                text=reply_body,
                reply_to_id=str(published["post_id"]),
            )
        except Exception as exc:  # noqa: BLE001
            reply_error = (
                "返信コメントの投稿に失敗しました（Metaアプリで threads_manage_replies 権限の追加とトークン再発行が必要な場合があります）: "
                f"{exc}"
            )

    now_iso = datetime.now(timezone.utc).isoformat()
    history = load_history()
    if offer:
        history["offer_last_posted"][offer["offer_id"]] = now_iso
        history["recent_categories"] = (history["recent_categories"] + [offer.get("category_id")])[-10:]
        if worry_value:
            history["recent_night_topics"] = (history["recent_night_topics"] + [worry_value])[-20:]
    if topic_value:
        history["recent_morning_topics"] = (history["recent_morning_topics"] + [topic_value])[-20:]
    history["posts"].append(
        {
            "posted_at": now_iso,
            "post_type": args.post_type,
            "post_id": published.get("post_id"),
            "reply_post_id": reply_published.get("post_id") if reply_published else None,
            "offer_id": offer.get("offer_id") if offer else None,
            "service_name": offer.get("service_name") if offer else None,
            "category_id": offer.get("category_id") if offer else None,
            "category_label": offer.get("category_label") if offer else None,
            "lp_anchor_id": offer.get("lp_anchor_id") if offer else None,
            "topic": topic_value or worry_value or None,
            "text": text,
        }
    )
    save_history(history)

    site_update = None
    git_result = None
    if offer and not args.no_site_update:
        site_update = build_link_page()
        if not args.no_git_push:
            git_result = git_publish_docs(
                commit_message=f"比較まとめを更新: {offer.get('service_name', '')[:40]}"
            )

    _print_json(
        {
            "status": "published",
            "post_id": published.get("post_id"),
            "reply_post_id": reply_published.get("post_id") if reply_published else None,
            "reply_error": reply_error,
            "token_refreshed": bool(refresh_result.get("refreshed")),
            "char_count": len(text),
            "site_update": site_update,
            "git_publish": git_result,
        }
    )
    return 1 if reply_error else 0


# --------------------------------------------------------------------------
# パーサー
# --------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="転職アフィリエイト × Threads自動投稿 ＋ 比較まとめページ自動更新CLI"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("doctor", help="設定・案件マスター・Threads接続を確認する")
    p.set_defaults(func=cmd_doctor)

    p = sub.add_parser("init-token", help="トークン初期設定（短期→長期交換、または発行日時の記録）")
    p.add_argument(
        "--mark-issued",
        action="store_true",
        help="ユーザートークン生成ツールで発行した長期トークンの発行日時だけを記録する",
    )
    p.set_defaults(func=cmd_init_token)

    p = sub.add_parser("refresh-token", help="長期トークンの更新チェック・実行")
    p.add_argument("--force", action="store_true", help="経過日数に関わらず強制更新する")
    p.set_defaults(func=cmd_refresh_token)

    p = sub.add_parser("pick-morning-topic", help="朝の共感ポスト用テーマを1件選ぶ")
    p.set_defaults(func=cmd_pick_morning_topic)

    p = sub.add_parser("pick-offer", help="夜に紹介する案件と悩みテーマを選ぶ（7日ローテーション）")
    p.add_argument("--offer-id", help="手動で案件を指定する（テスト用）")
    p.set_defaults(func=cmd_pick_offer)

    p = sub.add_parser("build-site", help="比較まとめページ(docs/index.html)を生成する")
    p.add_argument("--push", action="store_true", help="生成後に docs/ をコミットしてGitHubへpushする")
    p.add_argument("--allow-dummy", action="store_true", help="ダミー案件を含んだままpushを許可する（確認用）")
    p.set_defaults(func=cmd_build_site)

    p = sub.add_parser("post", help="検証してThreadsへ投稿し、案件紹介時はまとめページも更新する")
    p.add_argument("--post-type", choices=("empathy", "offer"), required=True)
    p.add_argument("--text-file", help="投稿本文のUTF-8ファイル（例: data/night_draft.txt）")
    p.add_argument("--from-topic", action="store_true", help="直前の pick-morning-topic のテーマを記録する")
    p.add_argument("--from-offer", action="store_true", help="直前の pick-offer の案件を使う")
    p.add_argument("--reply-link", action="store_true", help="メイン投稿の返信コメントとしてリンクを自動投稿する")
    p.add_argument("--no-site-update", action="store_true", help="まとめページの更新をスキップ")
    p.add_argument("--no-git-push", action="store_true", help="GitHubへのpushをスキップ")
    p.add_argument("--dry-run", action="store_true", help="投稿せず検証結果だけ表示する")
    p.add_argument("--force", action="store_true", help="6時間以内の同種別投稿があっても投稿する（手動テスト用）")
    p.set_defaults(func=cmd_post)
    return parser


def main() -> int:
    args = build_parser().parse_args()
    try:
        return args.func(args)
    except ValueError as exc:
        _print_json({"status": "error", "message": str(exc)})
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
