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
from offers import is_listed

DOCS_DIR = PROJECT_ROOT / "docs"
DOCS_ASSETS_DIR = DOCS_DIR / "assets"
SITE_HTML_PATH = DOCS_DIR / "index.html"
NOJEKYLL_PATH = DOCS_DIR / ".nojekyll"
PROFILE_IMAGE_SOURCE = PROJECT_ROOT / "assets" / "profile.png"

PR_PREFIX_PATTERN = re.compile(r"^\s*(【\s*(PR|広告)\s*】|(PR|広告)\s*[｜|:：/／]?)\s*")
FOOTER_HINTS = ("返信欄", "リプ欄")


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
        "exclude": offer.get("exclude", []),
        "url": None if offer.get("is_dummy") else (offer.get("affiliate_url") or None),
        "dummy": bool(offer.get("is_dummy")),
    }


# --------------------------------------------------------------------------
# HTMLパーツ
# --------------------------------------------------------------------------


def _age_text(age_ids: list[str], age_labels: dict[str, str]) -> str:
    return "・".join(age_labels.get(a, a) for a in age_ids) or "全年代"


def _tag_pills(tag_ids: list[str], tag_labels: dict[str, str]) -> str:
    return "".join(f'<span class="pill">{_e(tag_labels.get(t, t))}</span>' for t in tag_ids)


def _cta(offer: dict[str, Any], *, small: bool = False) -> str:
    cls = "cta cta-sm" if small else "cta"
    if offer.get("is_dummy"):
        return f'<span class="{cls} cta-off">ダミー案件（提携後に公式リンクへ差し替え）</span>'
    if not offer.get("affiliate_url"):
        return f'<span class="{cls} cta-off">公式サイトへのリンクは準備中です</span>'
    return (
        f'<a class="{cls}" href="{_e(offer["affiliate_url"])}" target="_blank" rel="sponsored noopener">'
        f'公式サイトを見る<span class="cta-pr">PR</span></a>'
    )


def _render_offer_card(offer: dict[str, Any], age_labels: dict[str, str], tag_labels: dict[str, str]) -> str:
    strengths = "".join(f"<li>{_e(s)}</li>" for s in offer.get("strengths", []))
    cautions = "".join(f"<li>{_e(c)}</li>" for c in offer.get("cautions", []))
    dummy = '<span class="chip-dummy">ダミー</span>' if offer.get("is_dummy") else ""
    type_chip = f'<span class="service-type">{_e(offer["service_type"])}</span>' if offer.get("service_type") else ""
    area = f'<p class="service-area"><span>対象エリア</span>{_e(offer["area"])}</p>' if offer.get("area") else ""
    banner = offer.get("banner_html") or ""
    # ASPが発行した公式バナー／テキストリンクのコードは無改変で配置する
    banner_block = f'<div class="asp-banner">{banner}</div>' if banner and not offer.get("is_dummy") else ""
    cautions_block = (
        f'<div class="sub sub-warn">注意しておきたい点</div><ul class="list list-warn">{cautions}</ul>' if cautions else ""
    )
    return f"""
        <article class="service filterable" id="{_e(_anchor(offer))}" data-cat="{_e(offer.get('category_id'))}" data-ages="{_e(' '.join(offer.get('age_groups', [])))}">
          <div class="service-top">
            <span class="service-cat">{_e(offer.get('category_label'))}</span>{type_chip}{dummy}
          </div>
          <h3 class="service-name">{_e(offer.get('service_name'))}</h3>
          <p class="service-target"><span>向いている人</span>{_e(offer.get('target_audience'))}</p>
          {area}
          <div class="pills">{_tag_pills(offer.get('tags', []), tag_labels)}<span class="pill pill-age">{_e(_age_text(offer.get('age_groups', []), age_labels))}</span></div>
          <div class="sub">公開されている主な特徴</div>
          <ul class="list">{strengths}</ul>
          {cautions_block}
          {_cta(offer)}
          {banner_block}
        </article>"""


def _render_table_row(offer: dict[str, Any], age_labels: dict[str, str], tag_labels: dict[str, str]) -> str:
    tags = "".join(f"<span>{_e(tag_labels.get(t, t))}</span>" for t in offer.get("tags", []))
    return f"""
              <tr class="filterable" data-cat="{_e(offer.get('category_id'))}" data-ages="{_e(' '.join(offer.get('age_groups', [])))}">
                <th scope="row"><a href="#{_e(_anchor(offer))}">{_e(offer.get('service_name'))}</a></th>
                <td class="td-type">{_e(offer.get('service_type') or offer.get('category_label'))}</td>
                <td>{_e(_age_text(offer.get('age_groups', []), age_labels))}</td>
                <td class="td-area">{_e(offer.get('area', ''))}</td>
                <td class="td-tags">{tags}</td>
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
    asp_names = "・".join(site.get("asp_names", []))

    threads_url = persona.get("threads_url", "")
    threads_link = (
        f'<a class="operator-link" href="{_e(threads_url)}" target="_blank" rel="noopener">Threadsを見る →</a>'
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
        "__Q_COUNT__": str(len(questions)),
        "__CAT_CHIPS__": cat_chips,
        "__AGE_CHIPS__": age_chips,
        "__TABLE_ROWS__": "".join(_render_table_row(o, age_labels, tag_labels) for o in offers),
        "__CARDS__": "".join(_render_offer_card(o, age_labels, tag_labels) for o in offers),
        "__ARTICLES__": articles_section,
        "__UPDATED__": datetime.now().strftime("%Y.%m.%d"),
        "__DATA__": _json_for_script(script_data),
    }
    html_doc = PAGE_TEMPLATE
    for key, value in replacements.items():
        html_doc = html_doc.replace(key, value)
    SITE_HTML_PATH.write_text(html_doc, encoding="utf-8")
    return {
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
  <meta name="theme-color" content="#121c30" />
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Zen+Kaku+Gothic+New:wght@400;500;700;900&family=Outfit:wght@500;700&display=swap" rel="stylesheet" />
  <style>
    :root {
      --bg: #f6f3ee;
      --card: #ffffff;
      --ink: #121c30;
      --ink-2: #2b3850;
      --muted: #66707f;
      --line: #e7e1d7;
      --teal: #0e7c70;
      --teal-2: #19b4a2;
      --mint: #d9f2ee;
      --sun: #f2b45c;
      --sun-soft: #fdf1df;
      --warn: #9a5b12;
      --radius: 22px;
      --shadow: 0 1px 2px rgba(18, 28, 48, .04), 0 10px 30px rgba(18, 28, 48, .06);
    }
    * { box-sizing: border-box; }
    html { scroll-behavior: smooth; -webkit-text-size-adjust: 100%; }
    body {
      margin: 0; background: var(--bg); color: var(--ink);
      font-family: "Zen Kaku Gothic New", -apple-system, BlinkMacSystemFont, "Hiragino Sans", "Yu Gothic UI", Meiryo, sans-serif;
      font-size: 15px; line-height: 1.8; letter-spacing: .02em;
    }
    a { color: var(--teal); }
    .en { font-family: "Outfit", sans-serif; letter-spacing: .08em; }
    .pr-bar { background: #0b1322; color: rgba(255,255,255,.82); font-size: 11.5px; text-align: center; padding: 7px 14px; letter-spacing: .04em; }

    /* ---------- hero ---------- */
    .hero {
      position: relative; overflow: hidden; color: #fff;
      background:
        radial-gradient(600px 380px at 92% 8%, rgba(25,180,162,.45), transparent 60%),
        radial-gradient(520px 360px at -6% 100%, rgba(242,180,92,.28), transparent 60%),
        linear-gradient(160deg, #16223a 0%, #0f1829 100%);
      border-radius: 0 0 36px 36px;
    }
    .hero::before {
      content: ""; position: absolute; inset: 0; opacity: .14;
      background-image: linear-gradient(rgba(255,255,255,.35) 1px, transparent 1px), linear-gradient(90deg, rgba(255,255,255,.35) 1px, transparent 1px);
      background-size: 36px 36px;
      mask-image: radial-gradient(ellipse at 70% 30%, #000 10%, transparent 70%);
      -webkit-mask-image: radial-gradient(ellipse at 70% 30%, #000 10%, transparent 70%);
    }
    .hero-inner { position: relative; max-width: 920px; margin: 0 auto; padding: 48px 22px 40px; }
    .hero .eyebrow { color: var(--teal-2); }
    .hero h1 { font-size: clamp(27px, 6.4vw, 44px); line-height: 1.38; font-weight: 900; margin: 10px 0 14px; letter-spacing: .01em; }
    .hero h1 em { font-style: normal; background: linear-gradient(transparent 62%, rgba(25,180,162,.45) 62%); }
    .hero .lead { color: rgba(255,255,255,.78); max-width: 34em; margin: 0 0 26px; font-size: 14.5px; }
    .hero-actions { display: flex; flex-wrap: wrap; gap: 10px; }
    .btn {
      display: inline-flex; align-items: center; gap: 8px; text-decoration: none; font-weight: 700;
      border-radius: 999px; padding: 14px 22px; font-size: 15px; transition: transform .2s, box-shadow .2s, background .2s;
    }
    .btn-primary { background: linear-gradient(135deg, var(--teal-2), var(--teal)); color: #fff; box-shadow: 0 10px 24px rgba(25,180,162,.35); }
    .btn-primary:hover { transform: translateY(-2px); }
    .btn-ghost { color: #fff; border: 1px solid rgba(255,255,255,.3); }
    .btn-ghost:hover { background: rgba(255,255,255,.08); }
    .btn .time { font-size: 11px; background: rgba(255,255,255,.22); padding: 2px 8px; border-radius: 999px; }
    .operator {
      display: flex; align-items: flex-start; gap: 14px; margin-top: 30px; padding: 16px;
      background: rgba(255,255,255,.07); border: 1px solid rgba(255,255,255,.12); border-radius: 18px; backdrop-filter: blur(6px);
    }
    .avatar { width: 56px; height: 56px; border-radius: 50%; flex: none; object-fit: cover; border: 2px solid rgba(255,255,255,.4); }
    .avatar-text { display: grid; place-items: center; font-weight: 900; font-size: 22px; background: linear-gradient(135deg, var(--teal-2), var(--sun)); color: #fff; }
    .operator-body { min-width: 0; flex: 1; }
    .operator-name { font-weight: 700; font-size: 14px; }
    .operator-tag { color: rgba(255,255,255,.7); font-size: 12px; line-height: 1.6; }
    .operator-link { display: inline-block; margin-top: 6px; color: var(--teal-2); font-size: 12.5px; font-weight: 700; text-decoration: none; }
    .notice { max-width: 884px; margin: 18px 18px 0; background: var(--sun-soft); color: var(--warn); border-radius: 14px; padding: 10px 16px; font-size: 12.5px; }

    /* ---------- layout ---------- */
    .wrap { max-width: 920px; margin: 0 auto; padding: 0 18px 90px; }
    .section { margin-top: 64px; }
    .section-head { margin-bottom: 20px; }
    .eyebrow { font-family: "Outfit", sans-serif; font-size: 12px; font-weight: 700; letter-spacing: .18em; color: var(--teal); }
    .section-head h2 { font-size: clamp(21px, 4.8vw, 28px); line-height: 1.45; margin: 6px 0 6px; font-weight: 900; text-wrap: balance; }
    @media (min-width: 920px) { .notice { margin: 18px auto 0; } }
    .section-head p { margin: 0; color: var(--muted); font-size: 14px; }

    /* ---------- diagnosis ---------- */
    .quiz-card {
      position: relative; background: var(--card); border-radius: 28px; box-shadow: var(--shadow);
      padding: 28px 22px 22px; border: 1px solid var(--line); overflow: hidden;
    }
    .quiz-card::after { content: ""; position: absolute; right: -60px; top: -60px; width: 180px; height: 180px; border-radius: 50%; background: var(--mint); opacity: .7; z-index: 0; }
    .quiz-card > * { position: relative; z-index: 1; }
    .progress { height: 6px; background: #eef0f2; border-radius: 999px; overflow: hidden; }
    .progress-bar { height: 100%; width: 0; background: linear-gradient(90deg, var(--teal-2), var(--teal)); border-radius: inherit; transition: width .35s ease; }
    .q-step { margin: 18px 0 2px; font-size: 12px; color: var(--teal); font-weight: 700; }
    .q-text { font-size: clamp(19px, 4.6vw, 23px); font-weight: 900; line-height: 1.5; margin: 0 0 18px; }
    .q-options { display: grid; gap: 10px; }
    @media (min-width: 640px) { .q-options { grid-template-columns: 1fr 1fr; } }
    .q-option {
      display: flex; align-items: center; justify-content: space-between; gap: 10px; width: 100%;
      text-align: left; font: inherit; font-weight: 700; font-size: 15px; color: var(--ink);
      background: #fbfaf7; border: 1.5px solid var(--line); border-radius: 16px; padding: 15px 18px; cursor: pointer;
      transition: border-color .2s, background .2s, transform .15s;
    }
    .q-option::after { content: "→"; color: var(--teal); font-family: "Outfit", sans-serif; transition: transform .2s; }
    .q-option:hover, .q-option:focus-visible { border-color: var(--teal-2); background: #f2fbf9; outline: none; }
    .q-option:hover::after { transform: translateX(3px); }
    .q-option.picked { border-color: var(--teal); background: var(--mint); }
    .q-back { margin-top: 14px; background: none; border: 0; color: var(--muted); font: inherit; font-size: 13px; cursor: pointer; padding: 4px 0; }
    .q-back[hidden] { display: none; }
    .fade-in { animation: fade .35s ease both; }
    @keyframes fade { from { opacity: 0; transform: translateY(8px); } to { opacity: 1; transform: none; } }

    .result-head { display: flex; align-items: flex-end; justify-content: space-between; gap: 12px; flex-wrap: wrap; margin-bottom: 14px; }
    .result-head h3 { margin: 0; font-size: clamp(17px, 4.6vw, 20px); font-weight: 900; text-wrap: balance; }
    .result-answers { display: flex; flex-wrap: wrap; gap: 6px; margin: 0 0 16px; }
    .result-answers span { font-size: 11.5px; background: #f0eee9; color: var(--ink-2); padding: 3px 10px; border-radius: 999px; }
    .result-list { display: grid; gap: 12px; }
    .rec {
      position: relative; border: 1.5px solid var(--line); border-radius: 20px; padding: 18px 18px 16px 18px; background: #fff;
    }
    .rec.top { border: 2px solid transparent; background: linear-gradient(#fff, #fff) padding-box, linear-gradient(135deg, var(--teal-2), var(--sun)) border-box; }
    .rec-rank { display: inline-flex; align-items: center; gap: 6px; font-size: 12px; font-weight: 700; color: var(--muted); }
    .rec-rank b { display: inline-grid; place-items: center; width: 26px; height: 26px; border-radius: 50%; background: var(--ink); color: #fff; font-family: "Outfit", sans-serif; font-size: 13px; }
    .rec.top .rec-rank b { background: linear-gradient(135deg, var(--teal-2), var(--teal)); }
    .rec.top .rec-rank { color: var(--teal); }
    .rec-name { font-size: 18px; font-weight: 900; margin: 6px 0 4px; }
    .rec-target { font-size: 13px; color: var(--muted); margin: 0 0 10px; }
    .rec-type { font-size: 11.5px; font-weight: 700; color: var(--teal); margin: 0 0 6px; }
    .rec-reasons { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 14px; }
    .rec-reasons span { font-size: 12px; font-weight: 700; color: var(--teal); background: var(--mint); padding: 3px 10px; border-radius: 999px; }
    .rec-reasons span::before { content: "✓ "; }
    .rec-actions { display: flex; gap: 8px; flex-wrap: wrap; }
    .rec-actions .cta { flex: 1 1 200px; margin: 0; }
    .rec-more { display: inline-flex; align-items: center; justify-content: center; padding: 11px 16px; border-radius: 12px; border: 1px solid var(--line); color: var(--ink); text-decoration: none; font-size: 13.5px; font-weight: 700; flex: 0 1 auto; }
    .result-note { font-size: 12px; color: var(--muted); margin: 14px 0 0; }
    .result-tip { margin-top: 14px; font-size: 13px; background: var(--sun-soft); border-radius: 14px; padding: 12px 14px; color: #6c4a14; }
    .retry { margin-top: 14px; background: none; border: 1.5px solid var(--ink); color: var(--ink); border-radius: 999px; padding: 10px 18px; font: inherit; font-weight: 700; font-size: 13.5px; cursor: pointer; }

    /* ---------- compare ---------- */
    .filters { position: sticky; top: 0; z-index: 10; background: rgba(246,243,238,.92); backdrop-filter: blur(8px); padding: 10px 0 8px; margin: 0 -18px 16px; padding-left: 18px; padding-right: 18px; }
    .filter-row { display: flex; gap: 8px; align-items: center; overflow-x: auto; padding: 3px 0; scrollbar-width: none; }
    .filter-row::-webkit-scrollbar { display: none; }
    .filter-label { font-size: 11.5px; color: var(--muted); white-space: nowrap; min-width: 3em; font-weight: 700; }
    .chip { border: 1px solid var(--line); background: #fff; color: var(--ink); padding: 6px 14px; border-radius: 999px; font: inherit; font-size: 13px; white-space: nowrap; cursor: pointer; transition: background .2s, color .2s; }
    .chip.active { background: var(--ink); border-color: var(--ink); color: #fff; font-weight: 700; }
    .table-wrap { background: var(--card); border-radius: var(--radius); box-shadow: var(--shadow); border: 1px solid var(--line); overflow-x: auto; }
    table { width: 100%; border-collapse: collapse; font-size: 13.5px; min-width: 1000px; }
    th, td { text-align: left; padding: 14px 16px; border-bottom: 1px solid var(--line); vertical-align: top; }
    thead th { font-size: 11.5px; color: var(--muted); font-weight: 700; letter-spacing: .06em; background: #faf8f4; white-space: nowrap; }
    tbody tr:last-child th, tbody tr:last-child td { border-bottom: 0; }
    tbody th a { color: var(--ink); font-weight: 700; text-decoration: none; border-bottom: 2px solid var(--mint); }
    tbody th { position: sticky; left: 0; background: #fff; min-width: 140px; }
    .td-type { min-width: 150px; font-size: 12.5px; }
    .td-tags { min-width: 320px; }
    .td-tags span { display: inline-block; font-size: 11.5px; background: #f2f0eb; border-radius: 999px; padding: 1px 9px; margin: 0 4px 4px 0; }

    /* ---------- service cards ---------- */
    .services { display: grid; gap: 16px; }
    @media (min-width: 760px) { .services { grid-template-columns: 1fr 1fr; } }
    .service {
      background: var(--card); border-radius: var(--radius); box-shadow: var(--shadow); border: 1px solid var(--line);
      padding: 22px 20px; display: flex; flex-direction: column; scroll-margin-top: 110px; transition: transform .2s, box-shadow .2s;
    }
    .service:hover { transform: translateY(-2px); box-shadow: 0 14px 36px rgba(18,28,48,.1); }
    .service:target { outline: 3px solid var(--teal-2); outline-offset: 2px; }
    .service-top { display: flex; align-items: center; gap: 8px; }
    .service-cat { font-size: 11.5px; font-weight: 700; color: var(--teal); }
    .service-type { font-size: 10.5px; font-weight: 700; color: var(--ink); background: #eef1f4; padding: 1px 8px; border-radius: 999px; }
    .service-area { font-size: 12.5px; color: #4d5560; margin: -4px 0 12px; }
    .service-area span { font-weight: 700; margin-right: 8px; color: var(--ink); }
    .td-area { font-size: 12px; color: #4d5560; min-width: 170px; }
    .chip-dummy { font-size: 10.5px; font-weight: 700; color: var(--warn); background: var(--sun-soft); padding: 1px 8px; border-radius: 999px; }
    .service-name { font-size: 19px; font-weight: 900; margin: 4px 0 10px; line-height: 1.45; }
    .service-target { margin: 0 0 12px; font-size: 13.5px; background: #faf8f4; border-radius: 12px; padding: 10px 12px; }
    .service-target span { display: block; font-size: 11px; color: var(--muted); font-weight: 700; }
    .pills { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 6px; }
    .pill { font-size: 11.5px; border: 1px solid var(--line); border-radius: 999px; padding: 2px 10px; color: var(--ink-2); }
    .pill-age { background: var(--ink); color: #fff; border-color: var(--ink); }
    .sub { font-size: 11.5px; color: var(--muted); font-weight: 700; margin: 12px 0 4px; letter-spacing: .06em; }
    .sub-warn { color: var(--warn); }
    .list { list-style: none; margin: 0; padding: 0; font-size: 14px; }
    .list li { position: relative; padding-left: 1.5em; margin: 4px 0; }
    .list li::before { content: ""; position: absolute; left: .2em; top: .62em; width: .55em; height: .55em; border-radius: 50%; background: var(--teal-2); }
    .list-warn li::before { background: var(--sun); }
    .cta {
      display: flex; align-items: center; justify-content: center; gap: 8px; margin-top: auto; padding: 13px 16px;
      background: var(--ink); color: #fff; text-decoration: none; border-radius: 14px; font-weight: 700; font-size: 14px; transition: background .2s;
    }
    .service .cta { margin-top: 18px; }
    .cta:hover { background: var(--teal); }
    .cta-pr { font-size: 10px; border: 1px solid rgba(255,255,255,.55); border-radius: 4px; padding: 0 4px; font-family: "Outfit", sans-serif; }
    .cta-off { background: #d5d8dc; color: #4d5560; cursor: not-allowed; font-size: 12.5px; }
    .cta-off:hover { background: #d5d8dc; }
    .asp-banner { margin-top: 12px; text-align: center; overflow: hidden; }
    .empty { display: none; text-align: center; color: var(--muted); background: #fff; border: 1px dashed var(--line); border-radius: var(--radius); padding: 28px 16px; font-size: 14px; }

    /* ---------- articles ---------- */
    .articles { list-style: none; margin: 0; padding: 0; display: grid; gap: 12px; }
    @media (min-width: 760px) { .articles { grid-template-columns: 1fr 1fr 1fr; } }
    .article { background: var(--card); border-radius: 18px; border: 1px solid var(--line); padding: 16px 16px 14px; display: flex; flex-direction: column; }
    .article-meta { display: flex; gap: 10px; font-size: 11.5px; color: var(--muted); }
    .article-meta span:first-child { font-family: "Outfit", sans-serif; }
    .article-title { font-weight: 900; margin: 4px 0 6px; line-height: 1.55; }
    .article-summary { margin: 0 0 10px; font-size: 13px; color: var(--muted); flex: 1; }
    .article-link { font-size: 12.5px; font-weight: 700; text-decoration: none; }

    /* ---------- footer / fab ---------- */
    footer { margin-top: 72px; padding-top: 24px; border-top: 1px solid var(--line); font-size: 12px; color: var(--muted); }
    footer h2 { font-size: 13px; color: var(--ink); margin: 16px 0 4px; }
    footer p { margin: 0 0 6px; }
    .fab {
      position: fixed; right: 16px; bottom: 18px; z-index: 20; display: inline-flex; align-items: center; gap: 6px;
      background: linear-gradient(135deg, var(--teal-2), var(--teal)); color: #fff; text-decoration: none; font-weight: 700; font-size: 14px;
      padding: 12px 18px; border-radius: 999px; box-shadow: 0 10px 26px rgba(14,124,112,.4); transition: opacity .3s, transform .3s;
    }
    .fab.hide { opacity: 0; transform: translateY(20px); pointer-events: none; }
    @media (prefers-reduced-motion: reduce) { * { animation: none !important; transition: none !important; scroll-behavior: auto !important; } }
  </style>
</head>
<body>
  <div class="pr-bar">PR｜本ページはアフィリエイト広告__PR_NOTE__を利用しています</div>

  <header class="hero">
    <div class="hero-inner">
      <span class="eyebrow">CAREER CHANGE GUIDE</span>
      <h1>__SITE_TITLE__</h1>
      <p class="lead">__DESCRIPTION__いくつかの質問に答えるだけで、あなたの状況に合いそうなサービスがわかります。</p>
      <div class="hero-actions">
        <a class="btn btn-primary" href="#diagnosis">おすすめ診断をはじめる <span class="time">__Q_COUNT__問・約30秒</span></a>
        <a class="btn btn-ghost" href="#compare">比較表を見る</a>
      </div>
      <div class="operator">
        __AVATAR__
        <div class="operator-body">
          <div class="operator-name">__PERSONA_NAME__</div>
          <div class="operator-tag">__PERSONA_TAGLINE__</div>
          __THREADS_LINK__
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
        <p>__Q_COUNT__つの質問に答えると、各サービスの公開情報から合いそうな順に最大3つを表示します。</p>
      </div>
      <div class="quiz-card" id="quizCard" aria-live="polite"></div>
    </section>

    <section class="section" id="compare">
      <div class="section-head">
        <span class="eyebrow">02 — COMPARE</span>
        <h2>サービス比較表</h2>
        <p>悩みと年代で絞り込めます。サービス名をタップすると詳しい特徴へ移動します。</p>
      </div>
      <div class="filters">
        <div class="filter-row"><span class="filter-label">悩み</span>
          <button class="chip active" type="button" data-filter="cat" data-value="all">すべて</button>__CAT_CHIPS__
        </div>
        <div class="filter-row"><span class="filter-label">年代</span>
          <button class="chip active" type="button" data-filter="age" data-value="all">すべて</button>__AGE_CHIPS__
        </div>
      </div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>サービス</th><th>タイプ</th><th>対応年代</th><th>対象エリア（目安）</th><th>特徴</th></tr></thead>
          <tbody>__TABLE_ROWS__
          </tbody>
        </table>
      </div>
    </section>

    <section class="section" id="services">
      <div class="section-head">
        <span class="eyebrow">03 — SERVICES</span>
        <h2>各サービスの特徴と注意点</h2>
        <p>良い点だけでなく、事前に知っておきたい点もあわせて整理しています。</p>
      </div>
      <div class="services">__CARDS__
      </div>
      <div class="empty" id="emptyState">この条件に合うサービスはまだ掲載していません。条件を変えてお試しください。</div>
    </section>
__ARTICLES__

    <footer>
      <h2>広告について</h2>
      <p>当ページはアフィリエイトプログラムを利用しており、掲載リンク経由でサービスに登録・利用があった場合、運営者が報酬を受け取ることがあります。掲載順や診断結果は報酬額で決めていません。</p>
      <h2>掲載情報・診断について</h2>
      <p>各サービスの特徴は、公式サイト等で公開されている情報をもとに整理したものです。診断結果は回答内容と公開情報の相性を目安として示すもので、内定・年収アップ等の結果を保証するものではありません。最新の条件は必ず公式サイトでご確認ください。</p>
      <p class="en">Last updated __UPDATED__</p>
    </footer>
  </main>

  <a class="fab" id="fab" href="#diagnosis">おすすめ診断 →</a>

  <script>
  (function () {
    "use strict";
    var DATA = __DATA__;
    var Q = DATA.questions;
    var answers = [];
    var card = document.getElementById("quizCard");

    function esc(s) {
      return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
        return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
      });
    }

    function renderQuestion() {
      var i = answers.length;
      var q = Q[i];
      var pct = Math.round((i / Q.length) * 100);
      var opts = q.options.map(function (o, k) {
        return '<button type="button" class="q-option" data-k="' + k + '">' + esc(o.label) + "</button>";
      }).join("");
      card.innerHTML =
        '<div class="progress"><div class="progress-bar" style="width:' + pct + '%"></div></div>' +
        '<div class="fade-in"><div class="q-step en">Q' + (i + 1) + " / " + Q.length + "</div>" +
        '<h3 class="q-text">' + esc(q.text) + "</h3>" +
        '<div class="q-options">' + opts + "</div>" +
        '<button type="button" class="q-back"' + (i === 0 ? " hidden" : "") + ">← 前の質問にもどる</button></div>";
      card.querySelectorAll(".q-option").forEach(function (btn) {
        btn.addEventListener("click", function () {
          btn.classList.add("picked");
          answers.push(Number(btn.dataset.k));
          setTimeout(function () { answers.length >= Q.length ? renderResult() : renderQuestion(); }, 160);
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
      /* ぴったり合うものがないときは、年代に対応していて対象外にならないサービスを候補として出す */
      var loose = false;
      if (!ranked.length) {
        ranked = scored.filter(function (r) { return r.score > 0; }).sort(byScore).slice(0, 2);
        loose = ranked.length > 0;
      }
      var picked = answers.map(function (k, qi) { return "<span>" + esc(Q[qi].options[k].label) + "</span>"; }).join("");
      var list = ranked.map(function (r, idx) {
        var o = r.offer;
        var cta = o.url
          ? '<a class="cta" href="' + esc(o.url) + '" target="_blank" rel="sponsored noopener">公式サイトを見る<span class="cta-pr">PR</span></a>'
          : (o.dummy ? '<span class="cta cta-off">ダミー案件（提携後に差し替え）</span>'
                     : '<span class="cta cta-off">公式リンクは準備中です</span>');
        return '<article class="rec' + (idx === 0 ? " top" : "") + '">' +
          '<div class="rec-rank"><b>' + (idx + 1) + "</b>" + (idx === 0 ? "いちばん合いそう" : "こちらも候補") + "</div>" +
          '<div class="rec-name">' + esc(o.name) + "</div>" +
          (o.type ? '<div class="rec-type">' + esc(o.type) + (o.area ? "｜" + esc(o.area) : "") + "</div>" : "") +
          '<p class="rec-target">' + esc(o.target) + "</p>" +
          '<div class="rec-reasons">' + r.reasons.slice(0, 4).map(function (t) { return "<span>" + esc(t) + "</span>"; }).join("") + "</div>" +
          '<div class="rec-actions">' + cta + '<a class="rec-more" href="#' + esc(o.anchor) + '">特徴と注意点を見る</a></div>' +
          "</article>";
      }).join("");
      if (!list) {
        list = '<div class="empty" style="display:block">回答に合うサービスはまだ掲載していません。比較表から条件を変えて探してみてください。</div>';
      }
      card.innerHTML =
        '<div class="progress"><div class="progress-bar" style="width:100%"></div></div>' +
        '<div class="fade-in" style="margin-top:18px">' +
        '<div class="result-head"><h3>あなたに合いそうな転職サービス</h3></div>' +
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

    /* 比較表・カードのフィルタ */
    var state = { cat: "all", age: "all" };
    var items = document.querySelectorAll(".filterable");
    var services = document.querySelectorAll(".service");
    var empty = document.getElementById("emptyState");
    function applyFilter() {
      var visible = 0;
      items.forEach(function (el) {
        var okCat = state.cat === "all" || el.dataset.cat === state.cat;
        var okAge = state.age === "all" || (el.dataset.ages || "").split(" ").indexOf(state.age) !== -1;
        el.hidden = !(okCat && okAge);
      });
      services.forEach(function (el) { if (!el.hidden) visible++; });
      empty.style.display = visible ? "none" : "block";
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
    applyFilter();

    /* 診断エリアが見えている間は追従ボタンを隠す */
    var fab = document.getElementById("fab");
    var target = document.getElementById("diagnosis");
    var diagVisible = false;
    function updateFab() { fab.classList.toggle("hide", diagVisible || window.scrollY < 400); }
    if ("IntersectionObserver" in window) {
      new IntersectionObserver(function (entries) {
        diagVisible = entries[0].isIntersecting;
        updateFab();
      }, { threshold: 0.1 }).observe(target);
    }
    window.addEventListener("scroll", updateFab, { passive: true });
    updateFab();
  })();
  </script>
</body>
</html>
"""
