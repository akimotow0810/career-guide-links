"""GitHub Pages向け「転職サービス おすすめ診断 ＋ 比較まとめ」（docs/index.html）の生成と自動公開。"""

from __future__ import annotations

import html
import json
import re
import shutil
import subprocess
from datetime import datetime, timezone
from typing import Any

from env_utils import PROJECT_ROOT, load_history, load_offers, load_topics
from info_pages import build_info_pages, footer_links_html
from offers import is_listed

DOCS_DIR = PROJECT_ROOT / "docs"
DOCS_ASSETS_DIR = DOCS_DIR / "assets"
SITE_HTML_PATH = DOCS_DIR / "index.html"
NOJEKYLL_PATH = DOCS_DIR / ".nojekyll"
PROFILE_IMAGE_SOURCE = PROJECT_ROOT / "assets" / "profile.png"

PR_PREFIX_PATTERN = re.compile(r"^\s*(【\s*(PR|広告)\s*】|(PR|広告)\s*[｜|:：/／]?)\s*")
FOOTER_HINTS = ("返信欄", "リプ欄")

# 比較エリアのこだわり条件クイックフィルターに表示する代表的なタグIDと短いラベル
QUICK_TAG_ORDER = [
    ("inexperienced", "未経験OK"),
    ("line", "LINE相談可"),
    ("coaching", "キャリア設計から"),
    ("prep", "書類・面接対策"),
    ("remote", "リモート求人あり"),
    ("scout", "スカウト型"),
    ("self_search", "口コミ・情報充実"),
]


def _e(value: Any) -> str:
    return html.escape(str(value or ""), quote=True)


def _json_for_script(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False).replace("</", "<\\/")


def _anchor(offer: dict[str, Any]) -> str:
    return str(offer.get("lp_anchor_id") or offer["offer_id"].replace(":", "-"))


def _parse_dt(raw: str) -> datetime | None:
    try:
        dt = datetime.fromisoformat(raw)
    except (TypeError, ValueError):
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


# --------------------------------------------------------------------------
# データ整形
# --------------------------------------------------------------------------


def _article_from_post(post: dict[str, Any]) -> dict[str, Any] | None:
    """投稿履歴から「Threadsで解説したテーマ」カード用データを作る。"""
    text = str(post.get("text") or post.get("text_preview") or "")
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    lines = [ln for ln in lines if not any(h in ln for h in FOOTER_HINTS)]
    if not lines:
        return None
    title = PR_PREFIX_PATTERN.sub("", lines[0]).strip() or lines[0]
    summary = " ".join(lines[1:4])
    if len(summary) > 110:
        summary = summary[:109] + "…"
    dt = _parse_dt(str(post.get("posted_at") or ""))
    return {
        "title": title[:60],
        "summary": summary,
        "date": dt.astimezone().strftime("%Y.%m.%d") if dt else "",
        "anchor": str(post.get("lp_anchor_id") or ""),
        "service_name": str(post.get("service_name") or ""),
        "category_label": str(post.get("category_label") or ""),
    }


def _collect_articles(history: dict[str, Any], limit: int = 9) -> list[dict[str, Any]]:
    articles = []
    for post in reversed(history.get("posts", [])):
        if post.get("post_type") != "offer":
            continue
        article = _article_from_post(post)
        if article:
            articles.append(article)
        if len(articles) >= limit:
            break
    return articles


def _offer_for_script(offer: dict[str, Any]) -> dict[str, Any]:
    """診断スクリプトに渡す案件データ（公開して問題ない項目のみ）。"""
    return {
        "anchor": _anchor(offer),
        "name": offer.get("service_name", ""),
        "category_id": offer.get("category_id", ""),
        "category_label": offer.get("category_label", ""),
        "age_groups": offer.get("age_groups", []),
        "tags": offer.get("tags", []),
        "target": offer.get("target_audience", ""),
        "type": offer.get("service_type", ""),
        "area": offer.get("area", ""),
        "strengths": list(offer.get("strengths", []))[:2],
        "exclude": offer.get("exclude", []),
        "url": None if offer.get("is_dummy") else (offer.get("affiliate_url") or None),
        "dummy": bool(offer.get("is_dummy")),
    }


# --------------------------------------------------------------------------
# HTMLパーツ
# --------------------------------------------------------------------------

ARROW_SVG = (
    '<svg class="ic-arrow" width="16" height="16" viewBox="0 0 24 24" fill="none" '
    'stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<path d="M5 12h14"/><path d="m13 6 6 6-6 6"/></svg>'
)

PIN_SVG = (
    '<svg class="ic-inline" width="14" height="14" viewBox="0 0 24 24" fill="none" '
    'stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<path d="M20 10c0 6-8 12-8 12s-8-6-8-12a8 8 0 0 1 16 0Z"/><circle cx="12" cy="10" r="3"/></svg>'
)

CHECK_SVG = (
    '<svg class="ic-bullet" width="15" height="15" viewBox="0 0 24 24" fill="none" '
    'stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<path d="M20 6 9 17l-5-5"/></svg>'
)

INFO_SVG = (
    '<svg class="ic-bullet" width="15" height="15" viewBox="0 0 24 24" fill="none" '
    'stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<circle cx="12" cy="12" r="10"/><path d="M12 8v4"/><path d="M12 16h.01"/></svg>'
)


def _age_text(age_ids: list[str], age_labels: dict[str, str]) -> str:
    return "・".join(age_labels.get(a, a) for a in age_ids) or "全年代"


def _age_badges(age_ids: list[str], age_labels: dict[str, str]) -> str:
    if not age_ids:
        return '<span class="age-badge">全年代</span>'
    return "".join(f'<span class="age-badge">{_e(age_labels.get(a, a))}</span>' for a in age_ids)


def _tag_pills(tag_ids: list[str], tag_labels: dict[str, str]) -> str:
    return "".join(f'<span class="pill">{_e(tag_labels.get(t, t))}</span>' for t in tag_ids)


def _cta(offer: dict[str, Any], *, compact: bool = False) -> str:
    cls = "cta cta-compact" if compact else "cta"
    if offer.get("is_dummy"):
        return f'<span class="{cls} cta-off">ダミー案件（提携後に公式リンクへ差し替え）</span>'
    if not offer.get("affiliate_url"):
        return (
            f'<span class="{cls} cta-off">'
            f'<span class="cta-dot" aria-hidden="true"></span>公式リンクは現在準備中です</span>'
        )
    # ASPが広告リンクと一緒に発行する表示計測用の1x1画像（A8.netの0.gifなど）。あれば無改変で添える。
    pixel = offer.get("impression_pixel_url") or ""
    pixel_html = (
        f'<img class="asp-pixel" src="{_e(pixel)}" width="1" height="1" alt="" />'
        if pixel else ""
    )
    return (
        f'<a class="{cls} cta-live" href="{_e(offer["affiliate_url"])}" target="_blank" rel="sponsored noopener">'
        f'<span class="cta-text">公式サイトで詳細を見る</span>'
        f'<span class="cta-pr">PR</span>{ARROW_SVG}</a>{pixel_html}'
    )


def _render_offer_card(
    offer: dict[str, Any], index: int, age_labels: dict[str, str], tag_labels: dict[str, str]
) -> str:
    strengths = "".join(f"<li>{CHECK_SVG}<span>{_e(s)}</span></li>" for s in offer.get("strengths", []))
    cautions = "".join(f"<li>{INFO_SVG}<span>{_e(c)}</span></li>" for c in offer.get("cautions", []))
    dummy = '<span class="chip-dummy">ダミー</span>' if offer.get("is_dummy") else ""
    type_chip = f'<span class="service-type">{_e(offer["service_type"])}</span>' if offer.get("service_type") else ""
    area = (
        f'<div class="service-area">{PIN_SVG}<span class="meta-k">対象エリア</span>'
        f'<span class="meta-v">{_e(offer["area"])}</span></div>'
        if offer.get("area")
        else ""
    )
    banner = offer.get("banner_html") or ""
    # ASPが発行した公式バナー／テキストリンクのコードは無改変で配置する
    banner_block = f'<div class="asp-banner">{banner}</div>' if banner and not offer.get("is_dummy") else ""
    cautions_block = (
        f'<div class="caution-box"><div class="sub sub-warn">事前に知っておきたい点</div>'
        f'<ul class="list list-warn">{cautions}</ul></div>'
        if cautions
        else ""
    )
    num = f"{index:02d}"
    tags_attr = " ".join(offer.get("tags", []))
    has_live_url = bool(offer.get("affiliate_url")) and not offer.get("is_dummy")
    micro = (
        '<div class="cta-micro">＼ 最新の求人・対象条件を公式ページで確認 ／</div>'
        if has_live_url
        else '<div class="cta-micro cta-micro-muted">※ 提携手続き完了後に公式リンクを掲載予定です</div>'
    )
    return f"""
        <article class="service filterable" id="{_e(_anchor(offer))}" data-cat="{_e(offer.get('category_id'))}" data-ages="{_e(' '.join(offer.get('age_groups', [])))}" data-tags="{_e(tags_attr)}">
          <div class="service-head">
            <div class="service-head-main">
              <div class="service-top">
                <span class="service-num en">{num}</span>
                <span class="service-cat">{_e(offer.get('category_label'))}</span>
                {type_chip}{dummy}
              </div>
              <h3 class="service-name">{_e(offer.get('service_name'))}</h3>
            </div>
            <div class="service-ages" aria-label="対応年代">{_age_badges(offer.get('age_groups', []), age_labels)}</div>
          </div>

          <div class="service-grid">
            <div class="service-col-left">
              <div class="service-target">
                <span class="target-label">こんな人に向いています</span>
                <p>{_e(offer.get('target_audience'))}</p>
              </div>
              {area}
              <div class="pills">{_tag_pills(offer.get('tags', []), tag_labels)}</div>
            </div>

            <div class="service-col-right">
              <div class="strength-box">
                <div class="sub">公開されている主な特徴</div>
                <ul class="list">{strengths}</ul>
              </div>
              {cautions_block}
            </div>
          </div>

          <div class="service-foot">
            <div class="service-foot-cta">
              {micro}
              {_cta(offer)}
            </div>
            <a class="back-compare" href="#compare">一覧比較へ戻る ↑</a>
          </div>
          {banner_block}
        </article>"""


def _render_table_row(offer: dict[str, Any], age_labels: dict[str, str], tag_labels: dict[str, str]) -> str:
    tag_ids = list(offer.get("tags", []))
    shown_tags = tag_ids[:3]
    rest_count = max(0, len(tag_ids) - len(shown_tags))
    tags_html = "".join(f"<span>{_e(tag_labels.get(t, t))}</span>" for t in shown_tags)
    if rest_count:
        tags_html += f'<span class="tag-more">+{rest_count}</span>'

    anchor = _anchor(offer)
    has_live_url = bool(offer.get("affiliate_url")) and not offer.get("is_dummy")
    quick_btn = (
        f'<a class="tbl-cta tbl-cta-live" href="{_e(offer["affiliate_url"])}" target="_blank" rel="sponsored noopener">'
        f'公式へ<span class="tbl-pr">PR</span></a>'
        if has_live_url
        else ""
    )
    detail_btn = f'<a class="tbl-cta tbl-cta-detail" href="#{_e(anchor)}">詳細を見る ↓</a>'
    type_text = offer.get("service_type") or offer.get("category_label") or ""
    tags_attr = " ".join(tag_ids)
    return f"""
              <tr class="filterable" data-cat="{_e(offer.get('category_id'))}" data-ages="{_e(' '.join(offer.get('age_groups', [])))}" data-tags="{_e(tags_attr)}">
                <th scope="row" class="td-service">
                  <a class="tbl-name" href="#{_e(anchor)}">{_e(offer.get('service_name'))}</a>
                  <div class="tbl-type">{_e(type_text)}</div>
                </th>
                <td class="td-age" data-label="対応年代">
                  <div class="tbl-ages">{_age_badges(offer.get('age_groups', []), age_labels)}</div>
                </td>
                <td class="td-area" data-label="対象エリア">{_e(offer.get('area', ''))}</td>
                <td class="td-tags" data-label="主な特徴"><div class="tbl-tag-list">{tags_html}</div></td>
                <td class="td-action" data-label="詳細">{quick_btn}{detail_btn}</td>
              </tr>"""


def _render_article(article: dict[str, Any]) -> str:
    link = (
        f'<a class="article-link" href="#{_e(article["anchor"])}">{_e(article["service_name"] or "紹介したサービス")}の特徴を見る →</a>'
        if article["anchor"]
        else ""
    )
    return f"""
          <li class="article">
            <div class="article-meta"><span>{_e(article['date'])}</span><span>{_e(article['category_label'])}</span></div>
            <div class="article-title">{_e(article['title'])}</div>
            <p class="article-summary">{_e(article['summary'])}</p>
            {link}
          </li>"""


def _avatar_html(persona: dict[str, Any]) -> str:
    if PROFILE_IMAGE_SOURCE.exists():
        DOCS_ASSETS_DIR.mkdir(parents=True, exist_ok=True)
        shutil.copy2(PROFILE_IMAGE_SOURCE, DOCS_ASSETS_DIR / "profile.png")
        return '<img class="avatar" src="./assets/profile.png" alt="" width="56" height="56" />'
    initial = (persona.get("name") or "W").strip()[:1]
    return f'<span class="avatar avatar-text" aria-hidden="true">{_e(initial)}</span>'


# --------------------------------------------------------------------------
# ページ生成
# --------------------------------------------------------------------------


def build_link_page() -> dict[str, Any]:
    """`docs/index.html` を生成する。"""
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    NOJEKYLL_PATH.touch()

    topics = load_topics()
    persona = topics.get("persona", {})
    site = topics.get("site", {})
    categories = topics.get("categories", [])
    age_groups = topics.get("age_groups", [])
    tag_defs = topics.get("offer_tags", [])
    questions = topics.get("diagnosis", {}).get("questions", [])
    offers = [o for o in load_offers() if is_listed(o)]
    articles = _collect_articles(load_history())
    dummy_count = sum(1 for o in offers if o.get("is_dummy"))

    age_labels = {g["id"]: g["label"] for g in age_groups}
    tag_labels = {t["id"]: t["label"] for t in tag_defs}
    cat_labels = {c["id"]: c["label"] for c in categories}

    used_cats = {o.get("category_id") for o in offers}
    cat_chips = "".join(
        f'<button class="chip" type="button" data-filter="cat" data-value="{_e(c["id"])}">{_e(c["label"])}</button>'
        for c in categories
        if c.get("id") in used_cats
    )
    age_chips = "".join(
        f'<button class="chip" type="button" data-filter="age" data-value="{_e(g["id"])}">{_e(g["label"])}</button>'
        for g in age_groups
    )

    used_tags = {t for o in offers for t in o.get("tags", [])}
    quick_tag_chips = "".join(
        f'<button class="chip chip-tag" type="button" data-filter="tag" data-value="{_e(tid)}">{_e(label)}</button>'
        for tid, label in QUICK_TAG_ORDER
        if tid in used_tags
    )

    asp_names = "・".join(site.get("asp_names", []))

    threads_url = persona.get("threads_url", "")
    threads_link = (
        f'<a class="operator-link" href="{_e(threads_url)}" target="_blank" rel="noopener">Threadsの投稿を見る →</a>'
        if threads_url
        else ""
    )
    dummy_notice = (
        f'<div class="notice">現在は表示確認用のダミー案件（{dummy_count}件）を掲載しています。提携審査後に公式情報へ差し替えます。</div>'
        if dummy_count
        else ""
    )
    articles_section = (
        f"""
    <section class="section" id="articles">
      <div class="section-head"><span class="eyebrow">04 — NOTES</span><h2>Threadsで解説したテーマ</h2></div>
      <ul class="articles">{''.join(_render_article(a) for a in articles)}
      </ul>
    </section>"""
        if articles
        else ""
    )

    script_data = {
        "questions": questions,
        "offers": [_offer_for_script(o) for o in offers],
        "ageLabels": age_labels,
        "tagLabels": tag_labels,
        "catLabels": cat_labels,
    }

    replacements = {
        "__SITE_TITLE__": _e(site.get("title", "転職サービス比較まとめ")),
        "__DESCRIPTION__": _e(site.get("description", "")),
        "__PR_NOTE__": _e(f"（{asp_names}）" if asp_names else ""),
        "__AVATAR__": _avatar_html(persona),
        "__PERSONA_NAME__": _e(persona.get("name", "")),
        "__PERSONA_TAGLINE__": _e(persona.get("tagline", "")),
        "__THREADS_LINK__": threads_link,
        "__DUMMY_NOTICE__": dummy_notice,
        "__INFO_LINKS__": footer_links_html(),
        "__Q_COUNT__": str(len(questions)),
        "__OFFER_COUNT__": str(len(offers)),
        "__CAT_CHIPS__": cat_chips,
        "__AGE_CHIPS__": age_chips,
        "__TAG_CHIPS__": quick_tag_chips,
        "__TABLE_ROWS__": "".join(_render_table_row(o, age_labels, tag_labels) for o in offers),
        "__CARDS__": "".join(_render_offer_card(o, idx, age_labels, tag_labels) for idx, o in enumerate(offers, start=1)),
        "__ARTICLES__": articles_section,
        "__UPDATED__": datetime.now().strftime("%Y.%m.%d"),
        "__DATA__": _json_for_script(script_data),
    }
    html_doc = PAGE_TEMPLATE
    for key, value in replacements.items():
        html_doc = html_doc.replace(key, value)
    SITE_HTML_PATH.write_text(html_doc, encoding="utf-8")
    info_pages = build_info_pages(persona, site)
    return {
        "info_pages": info_pages,
        "html_path": str(SITE_HTML_PATH),
        "offer_count": len(offers),
        "dummy_offer_count": dummy_count,
        "article_count": len(articles),
        "question_count": len(questions),
    }


def git_publish_docs(commit_message: str = "比較まとめページを自動更新") -> dict[str, Any]:
    """docs/ 配下の変更をコミットしてGitHub Pagesへ自動プッシュする。"""
    if not (PROJECT_ROOT / ".git").exists():
        return {"pushed": False, "reason": "Gitリポジトリが未初期化のためローカル生成のみ完了しました"}

    def _run(args: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            args,
            cwd=str(PROJECT_ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )

    if not _run(["git", "remote"]).stdout.strip():
        return {"pushed": False, "reason": "GitHubリモートが未設定のためローカル生成のみ完了しました"}

    add_res = _run(["git", "add", "docs"])
    if add_res.returncode != 0:
        return {"pushed": False, "reason": f"git add 失敗: {add_res.stderr.strip()}"}

    if not _run(["git", "diff", "--cached", "--name-only"]).stdout.strip():
        return {"pushed": False, "reason": "docs/ に変更がないためスキップしました"}

    commit_res = _run(["git", "commit", "-m", commit_message])
    if commit_res.returncode != 0:
        return {"pushed": False, "reason": f"git commit 失敗: {commit_res.stderr.strip()}"}

    push_res = _run(["git", "push"])
    if push_res.returncode != 0:
        return {"pushed": False, "reason": f"git push 失敗: {push_res.stderr.strip()}"}
    return {"pushed": True, "message": "GitHub Pages（docs/）へ反映しました"}


# --------------------------------------------------------------------------
# テンプレート（__KEY__ をPython側で置換する。CSS/JSの波かっこはそのまま書ける）
# --------------------------------------------------------------------------

PAGE_TEMPLATE = r"""<!DOCTYPE html>
<html lang="ja">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>__SITE_TITLE__</title>
  <meta name="description" content="__DESCRIPTION__" />
  <meta property="og:title" content="__SITE_TITLE__" />
  <meta property="og:description" content="__DESCRIPTION__" />
  <meta property="og:type" content="website" />
  <meta name="theme-color" content="#0f1b2d" />
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Zen+Kaku+Gothic+New:wght@400;500;700;900&family=Outfit:wght@500;700;800&display=swap" rel="stylesheet" />
  <style>
    :root {
      --bg: #f5f7f6;
      --bg-warm: #f9f7f2;
      --surface: #ffffff;
      --ink: #0f1b2d;
      --ink-2: #334155;
      --muted: #5f6c7b;
      --line: #e2e8f0;
      --line-soft: #edf1f5;
      --teal: #0b7a6e;
      --teal-dark: #085f56;
      --teal-2: #14b8a6;
      --mint: #e6f7f5;
      --mint-strong: #ccf0eb;
      --accent: #e05d19;
      --accent-2: #f28422;
      --accent-soft: #fff4eb;
      --warn: #9a5308;
      --warn-bg: #fff8eb;
      --warn-line: #f5d8a8;
      --radius: 20px;
      --shadow-sm: 0 1px 2px rgba(15, 27, 45, .05), 0 4px 14px rgba(15, 27, 45, .04);
      --shadow-md: 0 4px 12px rgba(15, 27, 45, .06), 0 14px 34px rgba(15, 27, 45, .07);
      --shadow-cta: 0 10px 24px rgba(224, 93, 25, .32);
    }

    * { box-sizing: border-box; }
    html { scroll-behavior: smooth; -webkit-text-size-adjust: 100%; }
    body {
      margin: 0;
      background: var(--bg);
      color: var(--ink);
      font-family: "Zen Kaku Gothic New", -apple-system, BlinkMacSystemFont, "Hiragino Sans", "Yu Gothic UI", Meiryo, sans-serif;
      font-size: 15px;
      line-height: 1.75;
      letter-spacing: .015em;
    }
    a { color: var(--teal); }
    button { font-family: inherit; }
    .en { font-family: "Outfit", sans-serif; letter-spacing: .08em; }
    .ic-inline { vertical-align: -2px; flex: none; }
    .ic-arrow { flex: none; transition: transform .22s ease; }

    /* ---------- PRバー & スティッキーナビ ---------- */
    .pr-bar {
      background: #09111f;
      color: rgba(255, 255, 255, .82);
      font-size: 11px;
      text-align: center;
      padding: 6px 14px;
      letter-spacing: .03em;
    }
    .top-nav {
      position: sticky;
      top: 0;
      z-index: 40;
      background: rgba(255, 255, 255, .92);
      backdrop-filter: blur(12px);
      -webkit-backdrop-filter: blur(12px);
      border-bottom: 1px solid var(--line);
    }
    .top-nav-inner {
      max-width: 1080px;
      margin: 0 auto;
      padding: 10px 18px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
    }
    .brand {
      display: inline-flex;
      align-items: center;
      gap: 8px;
      text-decoration: none;
      color: var(--ink);
      font-weight: 900;
      font-size: 14px;
      white-space: nowrap;
    }
    .brand-dot {
      width: 10px;
      height: 10px;
      border-radius: 50%;
      background: linear-gradient(135deg, var(--teal-2), var(--accent-2));
      flex: none;
    }
    .nav-links {
      display: flex;
      align-items: center;
      gap: 6px;
      overflow-x: auto;
      scrollbar-width: none;
    }
    .nav-links::-webkit-scrollbar { display: none; }
    .nav-link {
      text-decoration: none;
      color: var(--ink-2);
      font-size: 12.5px;
      font-weight: 700;
      padding: 6px 12px;
      border-radius: 999px;
      white-space: nowrap;
      transition: background .18s, color .18s;
    }
    .nav-link:hover { background: var(--mint); color: var(--teal-dark); }
    .nav-link-cta {
      background: var(--accent-soft);
      color: var(--accent);
      border: 1px solid rgba(224, 93, 25, .22);
    }
    .nav-link-cta:hover { background: var(--accent); color: #fff; }
    @media (max-width: 560px) {
      .brand-sub { display: none; }
      .top-nav-inner { padding: 8px 12px; gap: 8px; }
      .nav-links { gap: 4px; }
      .nav-link { font-size: 11.5px; padding: 5px 9px; }
    }
    @media (max-width: 460px) {
      .brand { font-size: 13px; gap: 6px; }
      .brand-prefix { display: none; }
    }

    /* ---------- ヒーロー ---------- */
    .hero {
      position: relative;
      overflow: hidden;
      color: #fff;
      background:
        radial-gradient(640px 420px at 90% 8%, rgba(20, 184, 166, .34), transparent 62%),
        radial-gradient(500px 340px at 5% 96%, rgba(242, 132, 34, .22), transparent 60%),
        linear-gradient(155deg, #13223b 0%, #0d1729 100%);
    }
    .hero::before {
      content: "";
      position: absolute;
      inset: 0;
      opacity: .12;
      background-image:
        linear-gradient(rgba(255, 255, 255, .3) 1px, transparent 1px),
        linear-gradient(90deg, rgba(255, 255, 255, .3) 1px, transparent 1px);
      background-size: 40px 40px;
      mask-image: radial-gradient(ellipse at 70% 25%, #000 10%, transparent 72%);
      -webkit-mask-image: radial-gradient(ellipse at 70% 25%, #000 10%, transparent 72%);
    }
    .hero-inner {
      position: relative;
      max-width: 1080px;
      margin: 0 auto;
      padding: 40px 20px 44px;
      display: grid;
      gap: 28px;
      align-items: center;
    }
    @media (min-width: 860px) {
      .hero-inner {
        grid-template-columns: 1.35fr .95fr;
        padding: 54px 24px 56px;
        gap: 36px;
      }
    }
    .hero-eyebrow {
      display: inline-flex;
      align-items: center;
      gap: 8px;
      font-family: "Outfit", sans-serif;
      font-size: 11.5px;
      font-weight: 700;
      letter-spacing: .16em;
      color: #5eead4;
      background: rgba(20, 184, 166, .14);
      border: 1px solid rgba(94, 234, 212, .26);
      padding: 4px 12px;
      border-radius: 999px;
    }
    .hero h1 {
      font-size: clamp(24px, 4.8vw, 39px);
      line-height: 1.36;
      font-weight: 900;
      margin: 14px 0 12px;
      letter-spacing: .01em;
      word-break: auto-phrase;
      text-wrap: balance;
    }
    .hero .lead {
      color: rgba(255, 255, 255, .82);
      margin: 0 0 20px;
      font-size: 14.5px;
      max-width: 38em;
    }
    .hero-points {
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      margin: 0 0 24px;
      padding: 0;
      list-style: none;
    }
    .hero-points li {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      font-size: 12.5px;
      font-weight: 700;
      color: #e2f5f2;
      background: rgba(255, 255, 255, .08);
      border: 1px solid rgba(255, 255, 255, .14);
      border-radius: 999px;
      padding: 5px 12px;
    }
    .hero-points li::before {
      content: "✓";
      color: #5eead4;
      font-weight: 900;
    }
    .hero-actions {
      display: flex;
      flex-wrap: wrap;
      gap: 12px;
      align-items: center;
    }
    .btn {
      position: relative;
      overflow: hidden;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      gap: 8px;
      text-decoration: none;
      font-weight: 800;
      border-radius: 14px;
      padding: 15px 24px;
      font-size: 15px;
      transition: transform .2s ease, box-shadow .2s ease, background .2s ease;
    }
    .btn-primary {
      background: linear-gradient(135deg, var(--accent-2), var(--accent));
      color: #fff;
      box-shadow: var(--shadow-cta);
    }
    .btn-primary::after {
      content: "";
      position: absolute;
      inset: 0;
      background: linear-gradient(110deg, transparent 25%, rgba(255, 255, 255, .28) 50%, transparent 75%);
      transform: translateX(-120%);
      animation: shimmer 4.2s ease-in-out infinite;
    }
    @keyframes shimmer {
      0%, 72% { transform: translateX(-120%); }
      100% { transform: translateX(120%); }
    }
    .btn-primary:hover {
      transform: translateY(-2px);
      box-shadow: 0 14px 28px rgba(224, 93, 25, .42);
    }
    .btn-primary:hover .ic-arrow { transform: translateX(4px); }
    .btn-ghost {
      color: #fff;
      background: rgba(255, 255, 255, .06);
      border: 1px solid rgba(255, 255, 255, .28);
    }
    .btn-ghost:hover { background: rgba(255, 255, 255, .14); transform: translateY(-1px); }
    .btn .time {
      font-size: 11px;
      font-weight: 700;
      background: rgba(255, 255, 255, .22);
      padding: 2px 9px;
      border-radius: 999px;
    }
    @media (max-width: 560px) {
      .hero-actions .btn { width: 100%; }
    }

    /* ヒーロー右側パネル（使い方＋運営者） */
    .hero-side { display: grid; gap: 12px; }
    .guide-mini {
      background: rgba(255, 255, 255, .07);
      border: 1px solid rgba(255, 255, 255, .13);
      border-radius: 18px;
      padding: 16px 18px;
      backdrop-filter: blur(8px);
    }
    .guide-mini-title {
      font-size: 12px;
      font-weight: 700;
      color: #5eead4;
      margin: 0 0 10px;
      letter-spacing: .06em;
    }
    .guide-steps {
      margin: 0;
      padding: 0;
      list-style: none;
      display: grid;
      gap: 8px;
    }
    .guide-steps li {
      display: flex;
      align-items: baseline;
      gap: 10px;
      font-size: 12.5px;
      line-height: 1.6;
      color: rgba(255, 255, 255, .88);
      word-break: auto-phrase;
    }
    .guide-steps b {
      display: inline-grid;
      place-items: center;
      width: 22px;
      height: 22px;
      border-radius: 50%;
      background: rgba(20, 184, 166, .24);
      color: #5eead4;
      font-family: "Outfit", sans-serif;
      font-size: 11.5px;
      flex: none;
    }
    .operator {
      display: flex;
      align-items: flex-start;
      gap: 14px;
      padding: 16px 18px;
      background: rgba(255, 255, 255, .06);
      border: 1px solid rgba(255, 255, 255, .12);
      border-radius: 18px;
    }
    .avatar {
      width: 52px;
      height: 52px;
      border-radius: 50%;
      flex: none;
      object-fit: cover;
      border: 2px solid rgba(255, 255, 255, .36);
    }
    .avatar-text {
      display: grid;
      place-items: center;
      font-weight: 900;
      font-size: 20px;
      background: linear-gradient(135deg, var(--teal-2), var(--accent-2));
      color: #fff;
    }
    .operator-body { min-width: 0; flex: 1; }
    .operator-role {
      font-size: 10.5px;
      font-weight: 700;
      color: rgba(255, 255, 255, .6);
      letter-spacing: .06em;
    }
    .operator-name { font-weight: 800; font-size: 14px; margin-top: 1px; }
    .operator-tag { color: rgba(255, 255, 255, .76); font-size: 12px; line-height: 1.55; margin-top: 4px; }
    .operator-link {
      display: inline-flex;
      align-items: center;
      gap: 4px;
      margin-top: 8px;
      color: #5eead4;
      font-size: 12px;
      font-weight: 700;
      text-decoration: none;
    }
    .operator-link:hover { text-decoration: underline; }
    .operator-links { display: flex; flex-wrap: wrap; gap: 0 16px; }

    .notice {
      max-width: 1044px;
      margin: 18px auto 0;
      padding: 12px 18px;
      background: var(--warn-bg);
      color: var(--warn);
      border: 1px solid var(--warn-line);
      border-radius: 14px;
      font-size: 13px;
      font-weight: 500;
    }
    @media (max-width: 1080px) { .notice { margin: 18px 18px 0; } }

    /* ---------- 共通レイアウト ---------- */
    .wrap {
      max-width: 1080px;
      margin: 0 auto;
      padding: 0 18px 96px;
    }
    .section {
      margin-top: 56px;
      scroll-margin-top: 68px;
    }
    .section-head {
      margin-bottom: 20px;
    }
    .eyebrow {
      display: inline-block;
      font-family: "Outfit", sans-serif;
      font-size: 12px;
      font-weight: 800;
      letter-spacing: .16em;
      color: var(--teal);
    }
    .section-head h2 {
      font-size: clamp(21px, 4.4vw, 29px);
      line-height: 1.38;
      margin: 4px 0 6px;
      font-weight: 900;
    }
    .section-head p {
      margin: 0;
      color: var(--muted);
      font-size: 14px;
    }

    /* ---------- 01: おすすめ診断 ---------- */
    .quiz-card {
      position: relative;
      background: var(--surface);
      border-radius: 26px;
      box-shadow: var(--shadow-md);
      padding: 26px 24px 24px;
      border: 1px solid var(--line);
      overflow: hidden;
    }
    .quiz-card::before {
      content: "";
      position: absolute;
      top: 0;
      left: 0;
      right: 0;
      height: 4px;
      background: linear-gradient(90deg, var(--teal-2), var(--teal), var(--accent-2));
    }
    @media (max-width: 600px) { .quiz-card { padding: 22px 16px 20px; border-radius: 22px; } }
    .quiz-meta {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      margin-bottom: 10px;
    }
    .q-step {
      font-size: 12.5px;
      color: var(--teal);
      font-weight: 800;
    }
    .q-remain {
      font-size: 12px;
      font-weight: 700;
      color: var(--muted);
      background: var(--bg);
      padding: 2px 10px;
      border-radius: 999px;
    }
    .progress {
      height: 8px;
      background: #e9eff4;
      border-radius: 999px;
      overflow: hidden;
    }
    .progress-bar {
      height: 100%;
      width: 0;
      background: linear-gradient(90deg, var(--teal-2), var(--teal));
      border-radius: inherit;
      transition: width .35s cubic-bezier(.4, 0, .2, 1);
    }
    .picked-trail {
      display: flex;
      flex-wrap: wrap;
      gap: 6px;
      margin: 14px 0 0;
    }
    .picked-trail span {
      font-size: 11.5px;
      font-weight: 700;
      color: var(--teal-dark);
      background: var(--mint);
      padding: 2px 10px;
      border-radius: 999px;
    }
    .q-text {
      font-size: clamp(19px, 4.2vw, 24px);
      font-weight: 900;
      line-height: 1.45;
      margin: 18px 0 18px;
    }
    .q-options {
      display: grid;
      gap: 10px;
    }
    @media (min-width: 640px) { .q-options { grid-template-columns: 1fr 1fr; gap: 12px; } }
    .q-option {
      display: flex;
      align-items: center;
      gap: 12px;
      width: 100%;
      text-align: left;
      font-size: 15px;
      font-weight: 700;
      color: var(--ink);
      background: #fbfcfd;
      border: 1.5px solid var(--line);
      border-radius: 16px;
      padding: 15px 16px;
      cursor: pointer;
      transition: border-color .18s, background .18s, transform .15s, box-shadow .18s;
    }
    .q-opt-ic {
      width: 34px;
      height: 34px;
      border-radius: 10px;
      background: var(--mint);
      color: var(--teal);
      display: grid;
      place-items: center;
      flex: none;
      transition: background .18s, color .18s;
    }
    .q-opt-label { flex: 1; line-height: 1.45; }
    .q-opt-go {
      width: 26px;
      height: 26px;
      border-radius: 50%;
      background: #eef2f6;
      color: var(--muted);
      display: grid;
      place-items: center;
      flex: none;
      font-family: "Outfit", sans-serif;
      font-size: 13px;
      transition: background .18s, color .18s, transform .18s;
    }
    .q-option:hover, .q-option:focus-visible {
      border-color: var(--teal-2);
      background: #f2fbf9;
      transform: translateY(-2px);
      box-shadow: 0 8px 20px rgba(11, 122, 110, .1);
      outline: none;
    }
    .q-option:hover .q-opt-ic { background: var(--teal); color: #fff; }
    .q-option:hover .q-opt-go { background: var(--teal); color: #fff; transform: translateX(2px); }
    .q-option.picked {
      border-color: var(--teal);
      background: var(--mint);
    }
    .q-option.picked .q-opt-ic,
    .q-option.picked .q-opt-go { background: var(--teal); color: #fff; }
    .q-foot {
      display: flex;
      align-items: center;
      justify-content: space-between;
      margin-top: 16px;
    }
    .q-back {
      background: none;
      border: 0;
      color: var(--muted);
      font-size: 13px;
      font-weight: 700;
      cursor: pointer;
      padding: 6px 4px;
      transition: color .18s;
    }
    .q-back:hover { color: var(--ink); }
    .q-back[hidden] { display: none; }
    .fade-in { animation: fade .32s ease both; }
    @keyframes fade { from { opacity: 0; transform: translateY(8px); } to { opacity: 1; transform: none; } }

    /* 診断結果 */
    .result-head {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      flex-wrap: wrap;
      margin: 18px 0 12px;
    }
    .result-head h3 {
      margin: 0;
      font-size: clamp(19px, 4.2vw, 23px);
      font-weight: 900;
    }
    .result-badge {
      font-size: 11.5px;
      font-weight: 800;
      color: var(--teal-dark);
      background: var(--mint);
      padding: 4px 12px;
      border-radius: 999px;
    }
    .result-answers {
      display: flex;
      flex-wrap: wrap;
      gap: 6px;
      margin: 0 0 18px;
    }
    .result-answers span {
      font-size: 11.5px;
      font-weight: 700;
      background: #f1f5f9;
      color: var(--ink-2);
      padding: 4px 11px;
      border-radius: 999px;
    }
    .result-list { display: grid; gap: 14px; }
    .rec {
      position: relative;
      border: 1.5px solid var(--line);
      border-radius: 20px;
      padding: 20px;
      background: #fff;
      transition: box-shadow .2s, transform .2s;
    }
    .rec:hover { box-shadow: var(--shadow-sm); }
    .rec.top {
      border: 2px solid transparent;
      background:
        linear-gradient(#ffffff, #ffffff) padding-box,
        linear-gradient(135deg, var(--teal-2), var(--accent-2)) border-box;
      box-shadow: 0 10px 28px rgba(11, 122, 110, .1);
    }
    .rec-top-row {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
      flex-wrap: wrap;
    }
    .rec-rank {
      display: inline-flex;
      align-items: center;
      gap: 8px;
      font-size: 12.5px;
      font-weight: 800;
      color: var(--muted);
    }
    .rec-rank b {
      display: inline-grid;
      place-items: center;
      width: 28px;
      height: 28px;
      border-radius: 50%;
      background: var(--ink);
      color: #fff;
      font-family: "Outfit", sans-serif;
      font-size: 13.5px;
    }
    .rec.top .rec-rank { color: var(--accent); }
    .rec.top .rec-rank b { background: linear-gradient(135deg, var(--accent-2), var(--accent)); }
    .rec-type {
      font-size: 11.5px;
      font-weight: 700;
      color: var(--teal-dark);
      background: var(--mint);
      padding: 3px 10px;
      border-radius: 999px;
    }
    .rec-name { font-size: 20px; font-weight: 900; margin: 10px 0 4px; line-height: 1.35; }
    .rec-area { font-size: 12px; color: var(--muted); margin: 0 0 8px; }
    .rec-target {
      font-size: 13.5px;
      color: var(--ink-2);
      background: var(--bg-warm);
      border-radius: 12px;
      padding: 10px 12px;
      margin: 0 0 12px;
    }
    .rec-points {
      margin: 0 0 12px;
      padding: 0;
      list-style: none;
      display: grid;
      gap: 5px;
      font-size: 13.5px;
      color: var(--ink-2);
    }
    .rec-points li {
      display: flex;
      align-items: flex-start;
      gap: 7px;
    }
    .rec-points li::before {
      content: "●";
      color: var(--teal-2);
      font-size: 9px;
      margin-top: 6px;
      flex: none;
    }
    .rec-reasons {
      display: flex;
      flex-wrap: wrap;
      gap: 6px;
      margin-bottom: 16px;
    }
    .rec-reasons span {
      font-size: 12px;
      font-weight: 700;
      color: var(--teal-dark);
      background: var(--mint);
      padding: 3px 10px;
      border-radius: 999px;
    }
    .rec-reasons span::before { content: "✓ "; font-weight: 900; }
    .rec-actions {
      display: flex;
      gap: 10px;
      flex-wrap: wrap;
      align-items: center;
    }
    .rec-actions .cta { flex: 1 1 240px; }
    .rec-more {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      gap: 6px;
      padding: 13px 18px;
      border-radius: 14px;
      border: 1.5px solid var(--line);
      background: #fff;
      color: var(--ink);
      text-decoration: none;
      font-size: 14px;
      font-weight: 800;
      transition: border-color .18s, background .18s, color .18s, transform .15s;
    }
    .rec-more:hover {
      border-color: var(--teal);
      background: var(--mint);
      color: var(--teal-dark);
      transform: translateY(-1px);
    }
    .rec-more-primary {
      flex: 1 1 240px;
      border-color: var(--teal);
      background: linear-gradient(135deg, var(--teal-2), var(--teal));
      color: #fff;
      box-shadow: 0 8px 20px rgba(11, 122, 110, .24);
    }
    .rec-more-primary:hover {
      background: linear-gradient(135deg, var(--teal), var(--teal-dark));
      color: #fff;
      border-color: var(--teal-dark);
    }
    .rec-status-pill {
      font-size: 12px;
      font-weight: 700;
      color: var(--muted);
      background: #f1f5f9;
      padding: 8px 12px;
      border-radius: 10px;
    }
    .result-tip {
      margin-top: 16px;
      font-size: 13.5px;
      background: var(--warn-bg);
      border: 1px solid var(--warn-line);
      border-radius: 14px;
      padding: 13px 16px;
      color: #6b3f0a;
    }
    .result-note { font-size: 12px; color: var(--muted); margin: 12px 0 0; }
    .retry {
      margin-top: 16px;
      background: #fff;
      border: 1.5px solid var(--ink);
      color: var(--ink);
      border-radius: 999px;
      padding: 10px 20px;
      font-weight: 800;
      font-size: 13.5px;
      cursor: pointer;
      transition: background .18s, color .18s;
    }
    .retry:hover { background: var(--ink); color: #fff; }

    /* ---------- 02: 絞り込みパネル & 比較一覧 ---------- */
    .filter-panel {
      background: var(--surface);
      border: 1px solid var(--line);
      border-radius: 20px;
      padding: 18px 20px;
      box-shadow: var(--shadow-sm);
      margin-bottom: 18px;
      display: grid;
      gap: 14px;
    }
    .filter-group {
      display: grid;
      gap: 8px;
    }
    @media (min-width: 720px) {
      .filter-group {
        grid-template-columns: 84px 1fr;
        align-items: start;
        gap: 12px;
      }
    }
    .filter-label {
      font-size: 12px;
      font-weight: 800;
      color: var(--muted);
      padding-top: 6px;
      white-space: nowrap;
    }
    .chip-wrap {
      display: flex;
      flex-wrap: wrap;
      gap: 7px;
    }
    .chip {
      border: 1.5px solid var(--line);
      background: #fff;
      color: var(--ink-2);
      padding: 6px 13px;
      border-radius: 999px;
      font-size: 13px;
      font-weight: 700;
      cursor: pointer;
      transition: border-color .16s, background .16s, color .16s, transform .14s;
    }
    .chip:hover { border-color: var(--teal-2); color: var(--teal-dark); background: var(--mint); }
    .chip.active {
      background: var(--ink);
      border-color: var(--ink);
      color: #fff;
    }
    .chip-tag.active {
      background: var(--teal);
      border-color: var(--teal);
      color: #fff;
    }
    .filter-status {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      flex-wrap: wrap;
      padding-top: 12px;
      border-top: 1px solid var(--line-soft);
      font-size: 13px;
    }
    .hit-count {
      font-weight: 800;
      color: var(--ink);
    }
    .hit-count strong {
      font-family: "Outfit", sans-serif;
      font-size: 18px;
      color: var(--teal);
      margin: 0 2px;
    }
    .filter-reset {
      background: none;
      border: 1px solid var(--line);
      color: var(--muted);
      border-radius: 999px;
      padding: 5px 13px;
      font-size: 12px;
      font-weight: 700;
      cursor: pointer;
      transition: border-color .16s, color .16s, background .16s;
    }
    .filter-reset:hover { border-color: var(--ink); color: var(--ink); background: var(--bg); }
    .filter-reset[hidden] { display: none; }

    /* 比較テーブル（デスクトップは100%幅で横見切れゼロ、モバイルはカード化） */
    .table-wrap {
      background: var(--surface);
      border-radius: var(--radius);
      box-shadow: var(--shadow-sm);
      border: 1px solid var(--line);
      overflow: hidden;
    }
    table {
      width: 100%;
      border-collapse: collapse;
      font-size: 13.5px;
      table-layout: fixed;
    }
    colgroup .col-service { width: 23%; }
    colgroup .col-age { width: 16%; }
    colgroup .col-area { width: 18%; }
    colgroup .col-tags { width: 29%; }
    colgroup .col-action { width: 14%; }

    thead th {
      text-align: left;
      padding: 13px 14px;
      font-size: 11.5px;
      font-weight: 800;
      color: var(--muted);
      letter-spacing: .05em;
      background: #f8fafc;
      border-bottom: 1px solid var(--line);
    }
    tbody tr {
      transition: background .16s ease;
    }
    tbody tr:hover { background: #f8fcfb; }
    tbody th, tbody td {
      text-align: left;
      padding: 15px 14px;
      border-bottom: 1px solid var(--line-soft);
      vertical-align: middle;
      word-break: keep-all;
      overflow-wrap: anywhere;
    }
    tbody tr:last-child th, tbody tr:last-child td { border-bottom: 0; }
    .tbl-name {
      display: inline-block;
      color: var(--ink);
      font-size: 14.5px;
      font-weight: 900;
      text-decoration: none;
      line-height: 1.4;
      border-bottom: 2px solid var(--mint-strong);
      transition: color .16s, border-color .16s;
    }
    .tbl-name:hover { color: var(--teal); border-color: var(--teal); }
    .tbl-type {
      margin-top: 4px;
      font-size: 11.5px;
      font-weight: 700;
      color: var(--muted);
      line-height: 1.4;
    }
    .tbl-ages {
      display: flex;
      flex-wrap: wrap;
      gap: 4px;
    }
    .age-badge {
      display: inline-block;
      font-size: 11px;
      font-weight: 800;
      color: var(--ink);
      background: #eef2f6;
      border-radius: 6px;
      padding: 2px 7px;
      white-space: nowrap;
    }
    .td-area {
      font-size: 12.5px;
      color: var(--ink-2);
      line-height: 1.5;
    }
    .tbl-tag-list {
      display: flex;
      flex-wrap: wrap;
      gap: 5px;
    }
    .tbl-tag-list span {
      display: inline-block;
      font-size: 11.5px;
      font-weight: 700;
      color: var(--teal-dark);
      background: var(--mint);
      border-radius: 999px;
      padding: 2px 9px;
      line-height: 1.5;
    }
    .tbl-tag-list .tag-more {
      background: #edf1f5;
      color: var(--muted);
    }
    .td-action {
      text-align: right;
    }
    .tbl-cta {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      gap: 4px;
      width: 100%;
      padding: 8px 10px;
      border-radius: 10px;
      font-size: 12px;
      font-weight: 800;
      text-decoration: none;
      white-space: nowrap;
      transition: background .16s, color .16s, transform .14s;
    }
    .tbl-cta-live {
      background: linear-gradient(135deg, var(--accent-2), var(--accent));
      color: #fff;
      margin-bottom: 6px;
    }
    .tbl-cta-live:hover { transform: translateY(-1px); }
    .tbl-pr {
      font-size: 9.5px;
      border: 1px solid rgba(255, 255, 255, .6);
      border-radius: 3px;
      padding: 0 3px;
      font-family: "Outfit", sans-serif;
    }
    .tbl-cta-detail {
      background: #f1f5f9;
      color: var(--ink);
      border: 1px solid var(--line);
    }
    .tbl-cta-detail:hover {
      background: var(--ink);
      color: #fff;
      border-color: var(--ink);
    }

    /* モバイル（767px以下）は横スクロールせず見やすい比較カードに自動変換 */
    @media (max-width: 767px) {
      .table-wrap {
        background: transparent;
        border: 0;
        box-shadow: none;
        overflow: visible;
      }
      table, tbody, tr, th, td { display: block; width: 100%; }
      thead, colgroup { display: none; }
      tbody { display: grid; gap: 12px; }
      tbody tr {
        background: var(--surface);
        border: 1px solid var(--line);
        border-radius: 18px;
        padding: 16px;
        box-shadow: var(--shadow-sm);
      }
      tbody tr[hidden] { display: none; }
      tbody th, tbody td {
        padding: 0;
        border: 0;
      }
      .td-service {
        padding-bottom: 10px;
        margin-bottom: 10px;
        border-bottom: 1px solid var(--line-soft);
      }
      .tbl-name { font-size: 16px; }
      .td-age, .td-area, .td-tags {
        display: flex;
        align-items: flex-start;
        gap: 10px;
        margin-bottom: 8px;
      }
      .td-age::before, .td-area::before, .td-tags::before {
        content: attr(data-label);
        flex: none;
        width: 72px;
        font-size: 11px;
        font-weight: 800;
        color: var(--muted);
        padding-top: 2px;
      }
      .td-action {
        display: flex;
        gap: 8px;
        margin-top: 12px;
        padding-top: 12px;
        border-top: 1px solid var(--line-soft);
      }
      .tbl-cta-live { margin-bottom: 0; }
      .tbl-cta { padding: 10px 12px; font-size: 13px; }
    }

    /* ---------- 03: サービス詳細カード（奇数件でも美しい1カラム横長2ペイン） ---------- */
    .services {
      display: grid;
      gap: 20px;
    }
    .service {
      background: var(--surface);
      border-radius: 24px;
      box-shadow: var(--shadow-sm);
      border: 1px solid var(--line);
      padding: 24px 24px 20px;
      scroll-margin-top: 76px;
      transition: transform .2s ease, box-shadow .2s ease, border-color .2s ease;
    }
    @media (max-width: 600px) { .service { padding: 20px 16px 18px; border-radius: 20px; } }
    .service:hover {
      box-shadow: var(--shadow-md);
      border-color: #cbd5e1;
    }
    .service:target {
      border-color: var(--teal-2);
      box-shadow: 0 0 0 4px rgba(20, 184, 166, .18), var(--shadow-md);
    }
    .service-head {
      display: flex;
      align-items: flex-start;
      justify-content: space-between;
      gap: 14px;
      flex-wrap: wrap;
      padding-bottom: 16px;
      border-bottom: 1px solid var(--line-soft);
    }
    .service-top {
      display: flex;
      align-items: center;
      flex-wrap: wrap;
      gap: 8px;
    }
    .service-num {
      font-size: 11.5px;
      font-weight: 800;
      color: #fff;
      background: var(--ink);
      padding: 2px 8px;
      border-radius: 6px;
    }
    .service-cat {
      font-size: 12px;
      font-weight: 800;
      color: var(--teal);
    }
    .service-type {
      font-size: 11px;
      font-weight: 700;
      color: var(--ink-2);
      background: #eef2f6;
      padding: 2px 10px;
      border-radius: 999px;
    }
    .chip-dummy {
      font-size: 11px;
      font-weight: 800;
      color: var(--warn);
      background: var(--warn-bg);
      border: 1px solid var(--warn-line);
      padding: 1px 8px;
      border-radius: 999px;
    }
    .service-name {
      font-size: clamp(20px, 3.6vw, 24px);
      font-weight: 900;
      margin: 8px 0 0;
      line-height: 1.35;
    }
    .service-ages {
      display: flex;
      flex-wrap: wrap;
      gap: 6px;
      padding-top: 4px;
    }
    .service-ages .age-badge {
      background: var(--ink);
      color: #fff;
      padding: 4px 10px;
      border-radius: 999px;
      font-size: 11.5px;
    }

    .service-grid {
      display: grid;
      gap: 18px;
      margin-top: 18px;
    }
    @media (min-width: 820px) {
      .service-grid {
        grid-template-columns: 0.92fr 1.18fr;
        gap: 24px;
        align-items: start;
      }
    }
    .service-target {
      background: linear-gradient(180deg, #f3faf9 0%, #f8fcfb 100%);
      border: 1px solid var(--mint-strong);
      border-radius: 16px;
      padding: 14px 16px;
    }
    .target-label {
      display: inline-block;
      font-size: 11px;
      font-weight: 800;
      color: var(--teal-dark);
      background: #fff;
      border: 1px solid var(--mint-strong);
      padding: 2px 10px;
      border-radius: 999px;
      margin-bottom: 8px;
    }
    .service-target p {
      margin: 0;
      font-size: 14px;
      font-weight: 700;
      color: var(--ink);
      line-height: 1.65;
    }
    .service-area {
      display: flex;
      align-items: baseline;
      flex-wrap: wrap;
      gap: 6px;
      margin-top: 12px;
      padding: 10px 12px;
      background: #f8fafc;
      border-radius: 12px;
      font-size: 12.5px;
      color: var(--ink-2);
    }
    .service-area .ic-inline { color: var(--teal); }
    .service-area .meta-k { font-weight: 800; color: var(--ink); margin-right: 2px; }
    .pills {
      display: flex;
      flex-wrap: wrap;
      gap: 6px;
      margin-top: 12px;
    }
    .pill {
      font-size: 11.5px;
      font-weight: 700;
      border: 1px solid var(--line);
      background: #fff;
      border-radius: 999px;
      padding: 3px 10px;
      color: var(--ink-2);
    }

    .strength-box { margin-bottom: 14px; }
    .sub {
      font-size: 12px;
      color: var(--teal-dark);
      font-weight: 800;
      margin: 0 0 8px;
      letter-spacing: .04em;
    }
    .sub-warn { color: var(--warn); }
    .caution-box {
      background: var(--warn-bg);
      border: 1px solid var(--warn-line);
      border-radius: 14px;
      padding: 12px 14px;
    }
    .list {
      list-style: none;
      margin: 0;
      padding: 0;
      display: grid;
      gap: 7px;
      font-size: 14px;
      color: var(--ink-2);
    }
    .list li {
      display: flex;
      align-items: flex-start;
      gap: 8px;
      line-height: 1.6;
    }
    .ic-bullet {
      flex: none;
      margin-top: 4px;
      color: var(--teal);
    }
    .list-warn .ic-bullet { color: var(--warn); }
    .list-warn { font-size: 13px; color: #6e4210; }

    .service-foot {
      margin-top: 20px;
      padding-top: 16px;
      border-top: 1px solid var(--line-soft);
      display: flex;
      align-items: flex-end;
      justify-content: flex-start;
      gap: 16px;
      flex-wrap: wrap;
    }
    .service-foot-cta {
      flex: 1 1 320px;
      max-width: 440px;
    }
    .cta-micro {
      font-size: 11.5px;
      font-weight: 800;
      color: var(--accent);
      text-align: center;
      margin-bottom: 6px;
    }
    .cta-micro-muted {
      color: var(--muted);
      font-weight: 500;
      text-align: left;
    }
    .cta {
      position: relative;
      overflow: hidden;
      display: flex;
      align-items: center;
      justify-content: center;
      gap: 8px;
      padding: 14px 20px;
      border-radius: 14px;
      text-decoration: none;
      font-weight: 800;
      font-size: 15px;
      transition: transform .18s ease, box-shadow .18s ease, background .18s ease;
    }
    .asp-pixel { position: absolute; width: 1px; height: 1px; border: 0; opacity: 0; pointer-events: none; }
    .cta-live {
      background: linear-gradient(135deg, var(--accent-2), var(--accent));
      color: #fff;
      box-shadow: var(--shadow-cta);
    }
    .cta-live::after {
      content: "";
      position: absolute;
      inset: 0;
      background: linear-gradient(110deg, transparent 25%, rgba(255, 255, 255, .24) 50%, transparent 75%);
      transform: translateX(-120%);
      animation: shimmer 5s ease-in-out infinite;
    }
    .cta-live:hover {
      transform: translateY(-2px);
      box-shadow: 0 14px 28px rgba(224, 93, 25, .42);
    }
    .cta-live:hover .ic-arrow { transform: translateX(4px); }
    .cta-pr {
      font-size: 10px;
      font-weight: 800;
      border: 1px solid rgba(255, 255, 255, .65);
      border-radius: 4px;
      padding: 0 5px;
      line-height: 1.5;
      font-family: "Outfit", sans-serif;
    }
    .cta-off {
      background: #f1f5f9;
      color: #526071;
      border: 1px dashed #cbd5e1;
      font-size: 13px;
      font-weight: 700;
      cursor: default;
    }
    .cta-dot {
      width: 8px;
      height: 8px;
      border-radius: 50%;
      background: #94a3b8;
    }
    .back-compare {
      font-size: 12.5px;
      font-weight: 700;
      color: var(--muted);
      text-decoration: none;
      padding: 8px 12px;
      border-radius: 10px;
      transition: background .16s, color .16s;
    }
    .back-compare:hover { background: var(--bg); color: var(--ink); }
    .asp-banner { margin-top: 14px; text-align: center; overflow: hidden; }

    .empty {
      display: none;
      text-align: center;
      color: var(--muted);
      background: var(--surface);
      border: 1.5px dashed var(--line);
      border-radius: var(--radius);
      padding: 36px 18px;
      font-size: 14px;
    }
    .empty-btn {
      margin-top: 12px;
      background: var(--ink);
      color: #fff;
      border: 0;
      border-radius: 999px;
      padding: 9px 18px;
      font-size: 13px;
      font-weight: 700;
      cursor: pointer;
    }

    /* ---------- 04: Threads記事 ---------- */
    .articles { list-style: none; margin: 0; padding: 0; display: grid; gap: 14px; }
    @media (min-width: 760px) { .articles { grid-template-columns: repeat(3, 1fr); } }
    .article {
      background: var(--surface);
      border-radius: 18px;
      border: 1px solid var(--line);
      padding: 18px;
      display: flex;
      flex-direction: column;
      box-shadow: var(--shadow-sm);
    }
    .article-meta { display: flex; gap: 10px; font-size: 11.5px; color: var(--muted); font-weight: 700; }
    .article-meta span:first-child { font-family: "Outfit", sans-serif; }
    .article-title { font-weight: 900; margin: 6px 0 8px; line-height: 1.5; }
    .article-summary { margin: 0 0 12px; font-size: 13px; color: var(--muted); flex: 1; }
    .article-link { font-size: 12.5px; font-weight: 800; text-decoration: none; }
    .article-link:hover { text-decoration: underline; }

    /* ---------- フッター & 追従診断ボタン ---------- */
    footer {
      margin-top: 72px;
      padding: 28px 0 12px;
      border-top: 1px solid var(--line);
      font-size: 12.5px;
      color: var(--muted);
    }
    .footer-grid {
      display: grid;
      gap: 18px;
    }
    @media (min-width: 720px) { .footer-grid { grid-template-columns: 1fr 1fr; gap: 28px; } }
    footer h2 { font-size: 13px; color: var(--ink); margin: 0 0 6px; font-weight: 800; }
    footer p { margin: 0 0 8px; line-height: 1.7; }
    .info-links { display: flex; flex-wrap: wrap; gap: 6px 18px; margin-top: 18px; }
    .info-links a { color: var(--ink-2); font-weight: 700; text-decoration: none; }
    .info-links a:hover { color: var(--teal); text-decoration: underline; }
    .footer-updated { margin-top: 16px; font-size: 12px; color: #7c8796; }

    .fab {
      position: fixed;
      right: 18px;
      bottom: 20px;
      z-index: 35;
      display: inline-flex;
      align-items: center;
      gap: 8px;
      background: linear-gradient(135deg, var(--accent-2), var(--accent));
      color: #fff;
      text-decoration: none;
      font-weight: 800;
      font-size: 13.5px;
      padding: 12px 18px;
      border-radius: 999px;
      box-shadow: 0 10px 26px rgba(224, 93, 25, .4);
      transition: opacity .28s ease, transform .28s ease;
    }
    .fab:hover { transform: translateY(-2px); }
    .fab:hover .ic-arrow { transform: translateX(3px); }
    .fab.hide { opacity: 0; transform: translateY(20px); pointer-events: none; }

    @media (prefers-reduced-motion: reduce) {
      * { animation: none !important; transition: none !important; scroll-behavior: auto !important; }
    }
  </style>
</head>
<body>
  <div class="pr-bar">PR｜本ページはアフィリエイト広告__PR_NOTE__を利用しています</div>

  <nav class="top-nav" aria-label="ページ内ナビゲーション">
    <div class="top-nav-inner">
      <a class="brand" href="#">
        <span class="brand-dot" aria-hidden="true"></span>
        <span><span class="brand-prefix">転職サービス</span>比較メモ</span>
        <span class="brand-sub en" style="font-size:11px;color:var(--muted);font-weight:700;">CAREER GUIDE</span>
      </a>
      <div class="nav-links">
        <a class="nav-link nav-link-cta" href="#diagnosis">30秒診断</a>
        <a class="nav-link" href="#compare">一覧比較</a>
        <a class="nav-link" href="#services">詳細ガイド</a>
      </div>
    </div>
  </nav>

  <header class="hero">
    <div class="hero-inner">
      <div class="hero-main">
        <span class="hero-eyebrow">CAREER CHANGE GUIDE</span>
        <h1>__SITE_TITLE__</h1>
        <p class="lead">__DESCRIPTION__いくつかの質問に答えるだけで、あなたの状況に合いそうなサービスがわかります。</p>
        <ul class="hero-points">
          <li>全__OFFER_COUNT__サービスを整理</li>
          <li>良い点も注意点も併記</li>
          <li>登録不要・約30秒で診断</li>
        </ul>
        <div class="hero-actions">
          <a class="btn btn-primary" href="#diagnosis">
            <span>おすすめ診断をはじめる</span>
            <span class="time">__Q_COUNT__問・約30秒</span>
            <svg class="ic-arrow" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12h14"/><path d="m13 6 6 6-6 6"/></svg>
          </a>
          <a class="btn btn-ghost" href="#compare">比較表でじっくり探す</a>
        </div>
      </div>

      <div class="hero-side">
        <div class="guide-mini">
          <p class="guide-mini-title">このページの使い方</p>
          <ol class="guide-steps">
            <li><b>1</b><span>まずは__Q_COUNT__問診断で、自分の状況に合う候補を3つに絞る</span></li>
            <li><b>2</b><span>悩み・年代・こだわり条件で一覧を比較する</span></li>
            <li><b>3</b><span>特徴と「注意点」を見比べて、相性の良さそうな先を選ぶ</span></li>
          </ol>
        </div>
        <div class="operator">
          __AVATAR__
          <div class="operator-body">
            <div class="operator-role">運営者プロフィール</div>
            <div class="operator-name">__PERSONA_NAME__</div>
            <div class="operator-tag">__PERSONA_TAGLINE__</div>
            <div class="operator-links">__THREADS_LINK__<a class="operator-link" href="./about.html">運営者情報 →</a></div>
          </div>
        </div>
      </div>
    </div>
  </header>
  __DUMMY_NOTICE__

  <main class="wrap">
    <section class="section" id="diagnosis">
      <div class="section-head">
        <span class="eyebrow">01 — DIAGNOSIS</span>
        <h2>あなたに合う転職サービス診断</h2>
        <p>__Q_COUNT__つの質問にタップで答えるだけ。各サービスの公開情報から合いそうな順に最大3つを提案します。</p>
      </div>
      <div class="quiz-card" id="quizCard" aria-live="polite"></div>
    </section>

    <section class="section" id="compare">
      <div class="section-head">
        <span class="eyebrow">02 — COMPARE</span>
        <h2>悩み・条件でかんたん比較</h2>
        <p>気になる条件をタップすると、下の比較表と詳細ガイドがリアルタイムで絞り込まれます。</p>
      </div>

      <div class="filter-panel">
        <div class="filter-group">
          <span class="filter-label">悩み・分野</span>
          <div class="chip-wrap">
            <button class="chip active" type="button" data-filter="cat" data-value="all">すべて</button>__CAT_CHIPS__
          </div>
        </div>
        <div class="filter-group">
          <span class="filter-label">対象年代</span>
          <div class="chip-wrap">
            <button class="chip active" type="button" data-filter="age" data-value="all">すべて</button>__AGE_CHIPS__
          </div>
        </div>
        <div class="filter-group">
          <span class="filter-label">こだわり条件</span>
          <div class="chip-wrap">
            <button class="chip chip-tag active" type="button" data-filter="tag" data-value="all">指定なし</button>__TAG_CHIPS__
          </div>
        </div>
        <div class="filter-status">
          <div class="hit-count">該当サービス：<strong id="hitCount">__OFFER_COUNT__</strong>件 / 全__OFFER_COUNT__件</div>
          <button type="button" class="filter-reset" id="filterReset" hidden>絞り込みをリセット</button>
        </div>
      </div>

      <div class="table-wrap" id="compareTableWrap">
        <table>
          <colgroup>
            <col class="col-service" />
            <col class="col-age" />
            <col class="col-area" />
            <col class="col-tags" />
            <col class="col-action" />
          </colgroup>
          <thead>
            <tr>
              <th>サービス / タイプ</th>
              <th>対応年代</th>
              <th>対象エリア</th>
              <th>主な特徴</th>
              <th>詳細</th>
            </tr>
          </thead>
          <tbody>__TABLE_ROWS__
          </tbody>
        </table>
      </div>
    </section>

    <section class="section" id="services">
      <div class="section-head">
        <span class="eyebrow">03 — SERVICES</span>
        <h2>各サービスの特徴と注意点</h2>
        <p>良い点だけでなく、対象年齢やエリアなど事前に知っておきたい点も並べて整理しています。</p>
      </div>
      <div class="services">__CARDS__
      </div>
      <div class="empty" id="emptyState">
        <div>この条件に合うサービスはまだ掲載していません。条件を変えてお試しください。</div>
        <button type="button" class="empty-btn" id="emptyReset">すべての条件をリセットする</button>
      </div>
    </section>
__ARTICLES__

    <footer id="siteFooter">
      <div class="footer-grid">
        <div>
          <h2>広告について</h2>
          <p>当ページはアフィリエイトプログラムを利用しており、掲載リンク経由でサービスに登録・利用があった場合、運営者が報酬を受け取ることがあります。掲載順や診断結果は報酬額で決めていません。</p>
        </div>
        <div>
          <h2>掲載情報・診断について</h2>
          <p>各サービスの特徴は、公式サイト等で公開されている情報をもとに整理したものです。診断結果は回答内容と公開情報の相性を目安として示すもので、内定・年収アップ等の結果を保証するものではありません。最新の条件は必ず公式サイトでご確認ください。</p>
        </div>
      </div>
      __INFO_LINKS__
      <p class="footer-updated en">Last updated __UPDATED__</p>
    </footer>
  </main>

  <a class="fab hide" id="fab" href="#diagnosis">
    <span>30秒おすすめ診断</span>
    <svg class="ic-arrow" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12h14"/><path d="m13 6 6 6-6 6"/></svg>
  </a>

  <script>
  (function () {
    "use strict";
    var DATA = __DATA__;
    var Q = DATA.questions;
    var answers = [];
    var card = document.getElementById("quizCard");

    var ICONS = {
      "20s": '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="8" r="4"/><path d="M6 20v-2a4 4 0 0 1 4-4h4a4 4 0 0 1 4 4v2"/></svg>',
      "30s": '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="7" width="18" height="13" rx="2"/><path d="M8 7V5a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/></svg>',
      "40s": '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 2 2 7l10 5 10-5-10-5Z"/><path d="m2 17 10 5 10-5"/><path d="m2 12 10 5 10-5"/></svg>',
      "salary": '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m3 17 6-6 4 4 8-8"/><path d="M17 7h4v4"/></svg>',
      "challenge": '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 2v4"/><path d="m16.2 7.8 2.9-2.9"/><path d="M18 12h4"/><path d="m16.2 16.2 2.9 2.9"/><path d="M12 18v4"/><path d="m4.9 19.1 2.9-2.9"/><path d="M2 12h4"/><path d="m4.9 4.9 2.9 2.9"/></svg>',
      "stepup": '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 19V5"/><path d="m5 12 7-7 7 7"/></svg>',
      "sort": '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="M12 8v4l2.5 2.5"/></svg>',
      "it": '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8"/><path d="M12 16v4"/></svg>',
      "consulting": '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 3v18h18"/><path d="M7 14v4"/><path d="M12 10v8"/><path d="M17 6v12"/></svg>',
      "sales": '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/></svg>',
      "growth": '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M7 17 17 7"/><path d="M7 7h10v10"/></svg>',
      "undecided": '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/></svg>',
      "engineer": '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m16 18 6-6-6-6"/><path d="m8 6-6 6 6 6"/></svg>',
      "office": '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/></svg>',
      "consult": '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>',
      "line": '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="6" y="2" width="12" height="20" rx="2"/><path d="M12 18h.01"/></svg>',
      "scout": '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="2" y="4" width="20" height="16" rx="2"/><path d="m22 7-10 6L2 7"/></svg>',
      "self": '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M2 3h6a4 4 0 0 1 4 4v14a3 3 0 0 0-3-3H2z"/><path d="M22 3h-6a4 4 0 0 0-4 4v14a3 3 0 0 1 3-3h7z"/></svg>'
    };
    var DEFAULT_ICON = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="4"/></svg>';

    function esc(s) {
      return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
        return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
      });
    }

    function renderQuestion() {
      var i = answers.length;
      var q = Q[i];
      var pct = Math.round((i / Q.length) * 100);
      var remain = Q.length - i;
      var trail = answers.length
        ? '<div class="picked-trail">' + answers.map(function (k, qi) {
            return "<span>" + esc(Q[qi].options[k].label) + "</span>";
          }).join("") + "</div>"
        : "";
      var opts = q.options.map(function (o, k) {
        var ic = ICONS[o.value] || DEFAULT_ICON;
        return '<button type="button" class="q-option" data-k="' + k + '">' +
          '<span class="q-opt-ic" aria-hidden="true">' + ic + "</span>" +
          '<span class="q-opt-label">' + esc(o.label) + "</span>" +
          '<span class="q-opt-go" aria-hidden="true">→</span></button>';
      }).join("");
      card.innerHTML =
        '<div class="quiz-meta"><span class="q-step en">STEP ' + (i + 1) + " / " + Q.length + "</span>" +
        '<span class="q-remain">あと' + remain + "問</span></div>" +
        '<div class="progress"><div class="progress-bar" style="width:' + pct + '%"></div></div>' +
        trail +
        '<div class="fade-in">' +
        '<h3 class="q-text">' + esc(q.text) + "</h3>" +
        '<div class="q-options">' + opts + "</div>" +
        '<div class="q-foot"><button type="button" class="q-back"' + (i === 0 ? " hidden" : "") + ">← 前の質問にもどる</button></div></div>";
      card.querySelectorAll(".q-option").forEach(function (btn) {
        btn.addEventListener("click", function () {
          btn.classList.add("picked");
          answers.push(Number(btn.dataset.k));
          setTimeout(function () { answers.length >= Q.length ? renderResult() : renderQuestion(); }, 150);
        });
      });
      card.querySelector(".q-back").addEventListener("click", function () { answers.pop(); renderQuestion(); });
    }

    function score(offer) {
      var s = 0, hits = 0, reasons = [], ageReason = "";
      if (isExcluded(offer, answerMap())) { return { offer: offer, score: -99, hits: 0, reasons: [] }; }
      answers.forEach(function (k, qi) {
        var w = Q[qi].options[k].weights || {};
        if (w.age) {
          if (offer.age_groups.indexOf(w.age) !== -1) { s += 2; ageReason = (DATA.ageLabels[w.age] || w.age) + "に対応"; }
          else { s -= 8; }
        }
        Object.keys(w.categories || {}).forEach(function (cat) {
          if (offer.category_id === cat) { s += w.categories[cat]; hits++; reasons.push((DATA.catLabels[cat] || cat) + "が得意"); }
        });
        Object.keys(w.tags || {}).forEach(function (tag) {
          if (offer.tags.indexOf(tag) !== -1) { s += w.tags[tag]; hits++; reasons.push(DATA.tagLabels[tag] || tag); }
        });
      });
      if (ageReason) { reasons.push(ageReason); }
      return { offer: offer, score: s, hits: hits, reasons: reasons.filter(function (r, i, a) { return a.indexOf(r) === i; }) };
    }

    function answerMap() {
      var m = {};
      answers.forEach(function (k, qi) { if (Q[qi].id) { m[Q[qi].id] = Q[qi].options[k].value; } });
      return m;
    }

    /* 案件側の exclude（対象外の条件）に回答がすべて当てはまる案件は候補から外す */
    function isExcluded(offer, m) {
      return (offer.exclude || []).some(function (rule) {
        return Object.keys(rule).every(function (qid) { return rule[qid].indexOf(m[qid]) !== -1; });
      });
    }

    function renderResult() {
      var scored = DATA.offers.map(score).map(function (r, i) { r.order = i; return r; });
      var byScore = function (a, b) { return b.score - a.score || a.order - b.order; };
      var ranked = scored.filter(function (r) { return r.score > 0 && r.hits > 0; }).sort(byScore).slice(0, 3);
      var loose = false;
      if (!ranked.length) {
        ranked = scored.filter(function (r) { return r.score > 0; }).sort(byScore).slice(0, 2);
        loose = ranked.length > 0;
      }
      var picked = answers.map(function (k, qi) { return "<span>" + esc(Q[qi].options[k].label) + "</span>"; }).join("");
      var list = ranked.map(function (r, idx) {
        var o = r.offer;
        var points = (o.strengths || []).length
          ? '<ul class="rec-points">' + o.strengths.map(function (pt) { return "<li>" + esc(pt) + "</li>"; }).join("") + "</ul>"
          : "";
        var actionsHtml;
        if (o.url) {
          actionsHtml =
            '<a class="cta cta-live" href="' + esc(o.url) + '" target="_blank" rel="sponsored noopener">' +
            '<span class="cta-text">公式サイトで詳細を見る</span><span class="cta-pr">PR</span>' +
            '<svg class="ic-arrow" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12h14"/><path d="m13 6 6 6-6 6"/></svg></a>' +
            '<a class="rec-more" href="#' + esc(o.anchor) + '">特徴と注意点を見る</a>';
        } else {
          var statusText = o.dummy ? "ダミー案件（提携後に差し替え）" : "公式リンク準備中";
          actionsHtml =
            '<a class="rec-more rec-more-primary" href="#' + esc(o.anchor) + '">特徴と注意点を詳しく見る →</a>' +
            '<span class="rec-status-pill">' + statusText + "</span>";
        }
        return '<article class="rec' + (idx === 0 ? " top" : "") + '">' +
          '<div class="rec-top-row">' +
          '<div class="rec-rank"><b>' + (idx + 1) + "</b>" + (idx === 0 ? "いちばん合いそうな候補" : "あわせて比べたい候補") + "</div>" +
          (o.type ? '<span class="rec-type">' + esc(o.type) + "</span>" : "") +
          "</div>" +
          '<div class="rec-name">' + esc(o.name) + "</div>" +
          (o.area ? '<div class="rec-area">対象エリア：' + esc(o.area) + "</div>" : "") +
          '<p class="rec-target">' + esc(o.target) + "</p>" +
          points +
          '<div class="rec-reasons">' + r.reasons.slice(0, 4).map(function (t) { return "<span>" + esc(t) + "</span>"; }).join("") + "</div>" +
          '<div class="rec-actions">' + actionsHtml + "</div>" +
          "</article>";
      }).join("");
      if (!list) {
        list = '<div class="empty" style="display:block">回答に合うサービスはまだ掲載していません。比較表から条件を変えて探してみてください。</div>';
      }
      card.innerHTML =
        '<div class="quiz-meta"><span class="q-step en">RESULT</span><span class="q-remain">診断完了</span></div>' +
        '<div class="progress"><div class="progress-bar" style="width:100%"></div></div>' +
        '<div class="fade-in">' +
        '<div class="result-head"><h3>あなたに合いそうな転職サービス</h3><span class="result-badge">' + ranked.length + "件をピックアップ</span></div>" +
        '<div class="result-answers">' + picked + "</div>" +
        (loose ? '<p class="result-note" style="margin:0 0 12px">回答にぴったり合うサービスはまだ掲載していないため、年代に対応している幅広い相談先を表示しています。</p>' : "") +
        '<div class="result-list">' + list + "</div>" +
        (ranked.length > 1 ? '<div class="result-tip">💡 エージェントは担当者との相性も大切です。気になるものを2〜3社くらい比べてみると、自分に合う進め方が見つけやすくなります。</div>' : "") +
        '<p class="result-note">※ 回答内容と各サービスの公開情報をもとにした目安です。結果を保証するものではありません。</p>' +
        '<button type="button" class="retry">もう一度診断する</button></div>';
      card.querySelector(".retry").addEventListener("click", function () { answers = []; renderQuestion(); });
      card.scrollIntoView({ behavior: "smooth", block: "start" });
    }

    if (Q.length && DATA.offers.length) { renderQuestion(); }
    else { card.innerHTML = '<p class="result-note">診断は準備中です。</p>'; }

    /* 比較表・カードのフィルタ（悩み × 年代 × こだわり条件） */
    var state = { cat: "all", age: "all", tag: "all" };
    var items = document.querySelectorAll(".filterable");
    var services = document.querySelectorAll(".service");
    var empty = document.getElementById("emptyState");
    var tableWrap = document.getElementById("compareTableWrap");
    var hitCount = document.getElementById("hitCount");
    var resetBtn = document.getElementById("filterReset");
    var emptyResetBtn = document.getElementById("emptyReset");

    function applyFilter() {
      var visible = 0;
      items.forEach(function (el) {
        var okCat = state.cat === "all" || el.dataset.cat === state.cat;
        var okAge = state.age === "all" || (el.dataset.ages || "").split(" ").indexOf(state.age) !== -1;
        var okTag = state.tag === "all" || (el.dataset.tags || "").split(" ").indexOf(state.tag) !== -1;
        el.hidden = !(okCat && okAge && okTag);
      });
      services.forEach(function (el) { if (!el.hidden) visible++; });
      if (hitCount) hitCount.textContent = String(visible);
      var filtered = state.cat !== "all" || state.age !== "all" || state.tag !== "all";
      if (resetBtn) resetBtn.hidden = !filtered;
      if (tableWrap) tableWrap.style.display = visible ? "" : "none";
      if (empty) empty.style.display = visible ? "none" : "block";
    }

    function resetAllFilters() {
      state.cat = "all";
      state.age = "all";
      state.tag = "all";
      document.querySelectorAll(".chip").forEach(function (c) {
        c.classList.toggle("active", c.dataset.value === "all");
      });
      applyFilter();
    }

    document.querySelectorAll(".chip").forEach(function (chip) {
      chip.addEventListener("click", function () {
        var key = chip.dataset.filter;
        document.querySelectorAll('.chip[data-filter="' + key + '"]').forEach(function (c) { c.classList.remove("active"); });
        chip.classList.add("active");
        state[key] = chip.dataset.value;
        applyFilter();
      });
    });
    if (resetBtn) resetBtn.addEventListener("click", resetAllFilters);
    if (emptyResetBtn) emptyResetBtn.addEventListener("click", resetAllFilters);
    applyFilter();

    /* 診断エリアやフッターが見えている間は追従ボタンを隠して文字被りを防ぐ */
    var fab = document.getElementById("fab");
    var diagEl = document.getElementById("diagnosis");
    var footerEl = document.getElementById("siteFooter");
    var diagVisible = false;
    var footerVisible = false;
    function updateFab() {
      fab.classList.toggle("hide", diagVisible || footerVisible || window.scrollY < 460);
    }
    if ("IntersectionObserver" in window) {
      new IntersectionObserver(function (entries) {
        diagVisible = entries[0].isIntersecting;
        updateFab();
      }, { threshold: 0.08 }).observe(diagEl);
      if (footerEl) {
        new IntersectionObserver(function (entries) {
          footerVisible = entries[0].isIntersecting;
          updateFab();
        }, { threshold: 0.01, rootMargin: "0px 0px 140px 0px" }).observe(footerEl);
      }
    }
    window.addEventListener("scroll", updateFab, { passive: true });
    updateFab();
  })();
  </script>
</body>
</html>
"""
