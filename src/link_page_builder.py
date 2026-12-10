"""GitHub Pages向け「悩み別・年代別 転職サービス比較まとめ」（docs/index.html）の生成と自動公開。"""

from __future__ import annotations

import html
import re
import subprocess
from datetime import datetime, timezone
from typing import Any

from env_utils import PROJECT_ROOT, load_history, load_offers, load_topics
from offers import is_postable

DOCS_DIR = PROJECT_ROOT / "docs"
SITE_HTML_PATH = DOCS_DIR / "index.html"
NOJEKYLL_PATH = DOCS_DIR / ".nojekyll"

PR_PREFIX_PATTERN = re.compile(r"^\s*(【\s*(PR|広告)\s*】|(PR|広告)\s*[｜|:：/／]?)\s*")
FOOTER_HINTS = ("返信欄", "リプ欄")
JST_LABEL_FORMAT = "%Y/%m/%d"


def _e(value: Any) -> str:
    return html.escape(str(value or ""), quote=True)


def _parse_dt(raw: str) -> datetime | None:
    try:
        dt = datetime.fromisoformat(raw)
    except (TypeError, ValueError):
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _article_from_post(post: dict[str, Any]) -> dict[str, Any] | None:
    """投稿履歴から「Threadsで解説したテーマ」カード用データを作る。"""
    text = str(post.get("text") or post.get("text_preview") or "")
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    lines = [ln for ln in lines if not any(h in ln for h in FOOTER_HINTS)]
    if not lines:
        return None
    title = PR_PREFIX_PATTERN.sub("", lines[0]).strip() or lines[0]
    summary = " ".join(lines[1:4])
    if len(summary) > 120:
        summary = summary[:119] + "…"
    dt = _parse_dt(str(post.get("posted_at") or ""))
    return {
        "title": title[:60],
        "summary": summary,
        "date": dt.astimezone().strftime(JST_LABEL_FORMAT) if dt else "",
        "anchor": str(post.get("lp_anchor_id") or ""),
        "service_name": str(post.get("service_name") or ""),
        "category_label": str(post.get("category_label") or ""),
    }


def _collect_articles(history: dict[str, Any], limit: int = 12) -> list[dict[str, Any]]:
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


def _age_labels(age_ids: list[str], age_groups: list[dict[str, Any]]) -> str:
    labels = {g["id"]: g["label"] for g in age_groups}
    return "・".join(labels.get(a, a) for a in age_ids) or "全年代"


def _render_offer_card(offer: dict[str, Any], age_groups: list[dict[str, Any]]) -> str:
    anchor = _e(offer.get("lp_anchor_id") or offer["offer_id"].replace(":", "-"))
    ages = " ".join(_e(a) for a in offer.get("age_groups", []))
    strengths = "".join(f"<li>{_e(s)}</li>" for s in offer.get("strengths", []))
    cautions = "".join(f"<li>{_e(c)}</li>" for c in offer.get("cautions", []))
    dummy_badge = '<span class="badge badge-dummy">ダミー案件</span>' if offer.get("is_dummy") else ""

    if offer.get("is_dummy"):
        cta = '<span class="cta cta-disabled">ダミー案件（提携後に公式リンクへ差し替え）</span>'
    else:
        cta = (
            f'<a class="cta" href="{_e(offer["affiliate_url"])}" target="_blank" '
            f'rel="sponsored noopener">{_e(offer["service_name"])}の公式サイトを見る（PR）</a>'
        )
    # ASPが発行した公式バナー／テキストリンクのコードは無改変で配置する
    banner = offer.get("banner_html") or ""
    banner_block = f'<div class="asp-banner">{banner}</div>' if banner and not offer.get("is_dummy") else ""

    cautions_block = (
        f'<div class="card-sub">注意しておきたい点</div><ul class="cautions">{cautions}</ul>'
        if cautions
        else ""
    )
    return f"""
      <article class="offer-card filterable" id="{anchor}" data-cat="{_e(offer.get('category_id'))}" data-ages="{ages}">
        <div class="badges">
          <span class="badge">{_e(offer.get('category_label'))}</span>
          <span class="badge badge-age">{_e(_age_labels(offer.get('age_groups', []), age_groups))}</span>
          {dummy_badge}
        </div>
        <h3>{_e(offer.get('service_name'))}</h3>
        <p class="target"><strong>向いている人：</strong>{_e(offer.get('target_audience'))}</p>
        <div class="card-sub">公開されている主な特徴</div>
        <ul class="strengths">{strengths}</ul>
        {cautions_block}
        {cta}
        {banner_block}
      </article>"""


def _render_table_row(offer: dict[str, Any], age_groups: list[dict[str, Any]]) -> str:
    anchor = _e(offer.get("lp_anchor_id") or offer["offer_id"].replace(":", "-"))
    ages = " ".join(_e(a) for a in offer.get("age_groups", []))
    return f"""
          <tr class="filterable" data-cat="{_e(offer.get('category_id'))}" data-ages="{ages}">
            <th scope="row"><a href="#{anchor}">{_e(offer.get('service_name'))}</a></th>
            <td>{_e(offer.get('category_label'))}</td>
            <td>{_e(_age_labels(offer.get('age_groups', []), age_groups))}</td>
            <td>{_e(offer.get('target_audience'))}</td>
          </tr>"""


def _render_article(article: dict[str, Any]) -> str:
    link = (
        f'<a class="article-link" href="#{_e(article["anchor"])}">{_e(article["service_name"]) or "紹介したサービス"}の特徴を見る</a>'
        if article["anchor"]
        else ""
    )
    return f"""
        <li class="article">
          <div class="article-meta">{_e(article['date'])}　{_e(article['category_label'])}</div>
          <div class="article-title">{_e(article['title'])}</div>
          <p class="article-summary">{_e(article['summary'])}</p>
          {link}
        </li>"""


def build_link_page() -> dict[str, Any]:
    """`docs/index.html` を生成する。"""
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    NOJEKYLL_PATH.touch()

    topics = load_topics()
    persona = topics.get("persona", {})
    site = topics.get("site", {})
    categories = topics.get("categories", [])
    age_groups = topics.get("age_groups", [])
    offers = [o for o in load_offers() if is_postable(o)]
    articles = _collect_articles(load_history())
    dummy_count = sum(1 for o in offers if o.get("is_dummy"))

    # 案件があるカテゴリだけフィルタに出す（設定順を維持）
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
    cards = "".join(_render_offer_card(o, age_groups) for o in offers)
    rows = "".join(_render_table_row(o, age_groups) for o in offers)
    article_items = "".join(_render_article(a) for a in articles)
    asp_names = "・".join(_e(n) for n in site.get("asp_names", []))
    asp_note = f"（{asp_names}）" if asp_names else ""

    dummy_notice = (
        f'<div class="notice">※ 現在は表示確認用のダミー案件（{dummy_count}件）を掲載しています。提携審査後に公式情報へ差し替えます。</div>'
        if dummy_count
        else ""
    )
    articles_section = (
        f"""
    <section class="section">
      <h2>Threadsで解説したテーマ</h2>
      <ul class="articles">{article_items}
      </ul>
    </section>"""
        if article_items
        else ""
    )

    site_title = _e(site.get("title", "転職サービス比較まとめ"))
    description = _e(site.get("description", ""))
    updated_label = datetime.now().strftime("%Y/%m/%d")
    threads_url = _e(persona.get("threads_url", ""))
    threads_handle = _e(persona.get("threads_handle", ""))
    threads_link = (
        f'<a class="threads-link" href="{threads_url}" target="_blank" rel="noopener">Threads {threads_handle}</a>'
        if threads_url
        else ""
    )

    html_doc = f"""<!DOCTYPE html>
<html lang="ja">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{site_title}</title>
  <meta name="description" content="{description}" />
  <meta property="og:title" content="{site_title}" />
  <meta property="og:description" content="{description}" />
  <meta property="og:type" content="website" />
  <style>
    :root {{
      --bg: #f5f7f9;
      --surface: #ffffff;
      --navy: #1d3557;
      --teal: #2a7d74;
      --teal-dark: #1f625b;
      --soft: #e8f1f0;
      --text: #22303c;
      --muted: #5f6f7c;
      --border: #dde4ea;
      --warn: #8a5a14;
      --warn-bg: #fdf4e3;
    }}
    * {{ box-sizing: border-box; }}
    html {{ scroll-behavior: smooth; }}
    body {{
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Hiragino Sans", "Yu Gothic UI", "Meiryo", sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.7;
      font-size: 15px;
    }}
    a {{ color: var(--teal-dark); }}
    .pr-bar {{
      background: var(--navy);
      color: #fff;
      font-size: 12px;
      text-align: center;
      padding: 7px 12px;
    }}
    .wrap {{ max-width: 760px; margin: 0 auto; padding: 0 16px 56px; }}
    .hero {{ padding: 28px 0 8px; }}
    .hero h1 {{ font-size: 22px; line-height: 1.45; margin: 0 0 10px; color: var(--navy); }}
    .hero p {{ margin: 0 0 12px; color: var(--muted); font-size: 14px; }}
    .operator {{
      display: flex; flex-wrap: wrap; align-items: center; gap: 8px 12px;
      background: var(--surface); border: 1px solid var(--border); border-radius: 12px;
      padding: 12px 14px; font-size: 13px; color: var(--muted);
    }}
    .operator strong {{ color: var(--text); }}
    .threads-link {{
      margin-left: auto; text-decoration: none; font-weight: 600;
      background: var(--soft); padding: 4px 12px; border-radius: 999px;
    }}
    .notice {{
      margin-top: 14px; background: var(--warn-bg); color: var(--warn);
      border-radius: 10px; padding: 10px 14px; font-size: 13px;
    }}
    .section {{ margin-top: 32px; }}
    .section h2 {{
      font-size: 18px; color: var(--navy); margin: 0 0 12px;
      padding-left: 10px; border-left: 4px solid var(--teal);
    }}
    .filters {{
      position: sticky; top: 0; z-index: 5; background: var(--bg);
      padding: 10px 0; border-bottom: 1px solid var(--border);
    }}
    .filter-row {{ display: flex; gap: 8px; overflow-x: auto; padding: 3px 0; align-items: center; }}
    .filter-label {{ font-size: 12px; color: var(--muted); white-space: nowrap; min-width: 3.5em; }}
    .chip {{
      border: 1px solid var(--border); background: var(--surface); color: var(--text);
      padding: 6px 13px; border-radius: 999px; font-size: 13px; white-space: nowrap; cursor: pointer;
      font-family: inherit;
    }}
    .chip.active {{ background: var(--teal); border-color: var(--teal); color: #fff; font-weight: 600; }}
    .table-scroll {{ overflow-x: auto; background: var(--surface); border: 1px solid var(--border); border-radius: 12px; }}
    table {{ width: 100%; border-collapse: collapse; font-size: 13px; min-width: 560px; }}
    th, td {{ text-align: left; padding: 10px 12px; border-bottom: 1px solid var(--border); vertical-align: top; }}
    thead th {{ background: var(--soft); color: var(--navy); font-size: 12px; white-space: nowrap; }}
    tbody tr:last-child th, tbody tr:last-child td {{ border-bottom: none; }}
    tbody th a {{ font-weight: 700; text-decoration: none; }}
    .cards {{ display: grid; gap: 14px; }}
    .offer-card {{
      background: var(--surface); border: 1px solid var(--border); border-radius: 14px;
      padding: 18px; scroll-margin-top: 110px;
    }}
    .offer-card:target {{ border-color: var(--teal); box-shadow: 0 0 0 3px rgba(42, 125, 116, 0.18); }}
    .badges {{ display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 8px; }}
    .badge {{ font-size: 11px; background: var(--soft); color: var(--teal-dark); padding: 2px 9px; border-radius: 999px; font-weight: 600; }}
    .badge-age {{ background: #eef1f6; color: var(--navy); }}
    .badge-dummy {{ background: var(--warn-bg); color: var(--warn); }}
    .offer-card h3 {{ margin: 0 0 8px; font-size: 17px; color: var(--navy); }}
    .target {{ margin: 0 0 12px; font-size: 14px; }}
    .card-sub {{ font-size: 12px; color: var(--muted); font-weight: 700; margin: 10px 0 4px; }}
    .strengths, .cautions {{ margin: 0; padding-left: 0; list-style: none; font-size: 14px; }}
    .strengths li, .cautions li {{ position: relative; padding-left: 1.4em; margin: 3px 0; }}
    .strengths li::before {{ content: "✓"; position: absolute; left: 0; color: var(--teal); font-weight: 700; }}
    .cautions li::before {{ content: "!"; position: absolute; left: 0.3em; color: var(--warn); font-weight: 700; }}
    .cta {{
      display: block; margin-top: 16px; text-align: center; background: var(--teal); color: #fff;
      text-decoration: none; padding: 12px; border-radius: 10px; font-weight: 700; font-size: 14px;
    }}
    .cta:hover {{ background: var(--teal-dark); }}
    .cta-disabled {{ background: #c9d2d9; color: #4d5b66; cursor: not-allowed; }}
    .asp-banner {{ margin-top: 12px; text-align: center; overflow: hidden; }}
    .empty {{
      display: none; text-align: center; color: var(--muted); background: var(--surface);
      border: 1px dashed var(--border); border-radius: 12px; padding: 24px 16px; font-size: 14px;
    }}
    .articles {{ list-style: none; margin: 0; padding: 0; display: grid; gap: 10px; }}
    .article {{ background: var(--surface); border: 1px solid var(--border); border-radius: 12px; padding: 14px 16px; }}
    .article-meta {{ font-size: 12px; color: var(--muted); }}
    .article-title {{ font-weight: 700; margin: 2px 0 4px; }}
    .article-summary {{ margin: 0 0 6px; font-size: 13px; color: var(--muted); }}
    .article-link {{ font-size: 13px; font-weight: 600; }}
    .howto {{ background: var(--surface); border: 1px solid var(--border); border-radius: 12px; padding: 14px 18px; font-size: 14px; }}
    .howto ol {{ margin: 0; padding-left: 1.3em; }}
    footer {{ margin-top: 40px; font-size: 12px; color: var(--muted); border-top: 1px solid var(--border); padding-top: 16px; }}
    footer h2 {{ font-size: 13px; color: var(--text); margin: 14px 0 4px; }}
    footer p {{ margin: 0 0 6px; }}
  </style>
</head>
<body>
  <div class="pr-bar">PR｜本ページはアフィリエイト広告{asp_note}を利用しています</div>
  <div class="wrap">
    <header class="hero">
      <h1>{site_title}</h1>
      <p>{description}</p>
      <div class="operator">
        <span>運営：<strong>{_e(persona.get('name', ''))}</strong></span>
        {threads_link}
      </div>
      {dummy_notice}
    </header>

    <section class="section">
      <h2>このページの使い方</h2>
      <div class="howto">
        <ol>
          <li>下のボタンで「悩み」と「年代」を選ぶと、合いそうなサービスだけが表示されます。</li>
          <li>比較表で候補をしぼってから、各サービスの特徴・注意点を確認してください。</li>
          <li>掲載内容は各社が公開している情報をもとに整理しています。最新の条件は必ず公式サイトでご確認ください。</li>
        </ol>
      </div>
    </section>

    <div class="filters" id="filters">
      <div class="filter-row"><span class="filter-label">悩み</span>
        <button class="chip active" type="button" data-filter="cat" data-value="all">すべて</button>{cat_chips}
      </div>
      <div class="filter-row"><span class="filter-label">年代</span>
        <button class="chip active" type="button" data-filter="age" data-value="all">すべて</button>{age_chips}
      </div>
    </div>

    <section class="section">
      <h2>サービス比較表</h2>
      <div class="table-scroll">
        <table>
          <thead><tr><th>サービス</th><th>得意な悩み</th><th>対応年代</th><th>向いている人</th></tr></thead>
          <tbody>{rows}
          </tbody>
        </table>
      </div>
    </section>

    <section class="section">
      <h2>各サービスの特徴</h2>
      <div class="cards">{cards}
      </div>
      <div class="empty" id="emptyState">この条件に合うサービスはまだ掲載していません。条件を変えてお試しください。</div>
    </section>
{articles_section}

    <footer>
      <h2>広告について</h2>
      <p>当ページはアフィリエイトプログラムを利用しており、掲載リンク経由でサービスに登録・利用があった場合、運営者が報酬を受け取ることがあります。掲載順や内容は報酬額だけで決めていません。</p>
      <h2>掲載情報について</h2>
      <p>各サービスの特徴は、公式サイト等で公開されている情報をもとに整理したものです。内定・年収アップ等の結果を保証するものではありません。</p>
      <p>最終更新：{updated_label}</p>
    </footer>
  </div>

  <script>
    (function () {{
      var state = {{ cat: "all", age: "all" }};
      var chips = document.querySelectorAll(".chip");
      var items = document.querySelectorAll(".filterable");
      var cards = document.querySelectorAll(".offer-card");
      var empty = document.getElementById("emptyState");

      function apply() {{
        var visibleCards = 0;
        items.forEach(function (el) {{
          var okCat = state.cat === "all" || el.dataset.cat === state.cat;
          var ages = (el.dataset.ages || "").split(" ");
          var okAge = state.age === "all" || ages.indexOf(state.age) !== -1;
          el.hidden = !(okCat && okAge);
        }});
        cards.forEach(function (el) {{ if (!el.hidden) visibleCards++; }});
        empty.style.display = visibleCards ? "none" : "block";
      }}

      chips.forEach(function (chip) {{
        chip.addEventListener("click", function () {{
          var key = chip.dataset.filter;
          document.querySelectorAll('.chip[data-filter="' + key + '"]').forEach(function (c) {{
            c.classList.remove("active");
          }});
          chip.classList.add("active");
          state[key] = chip.dataset.value;
          apply();
        }});
      }});
      apply();
    }})();
  </script>
</body>
</html>
"""
    SITE_HTML_PATH.write_text(html_doc, encoding="utf-8")
    return {
        "html_path": str(SITE_HTML_PATH),
        "offer_count": len(offers),
        "dummy_offer_count": dummy_count,
        "article_count": len(articles),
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
