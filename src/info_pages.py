"""運営者情報・プライバシーポリシー・お問い合わせの静的ページを生成する。

ASPや広告主の提携審査で確認されることが多い3ページを、まとめページと同じトーンで
`docs/about.html` / `docs/privacy.html` / `docs/contact.html` に書き出す。
文面の元データは `config/topics.json` の `persona` と `site` から取る。
"""

from __future__ import annotations

import html
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DOCS_DIR = PROJECT_ROOT / "docs"

# 文面の基準日。内容を大きく改定したら更新する。
POLICY_ESTABLISHED = "2026年12月11日"
SITE_OPENED = "2026年12月"

# real_experience_notes のうち公開してよい職歴の骨格だけを載せる（5件目以降は投稿作成用の内部メモ）。
PUBLIC_CAREER_COUNT = 4

INFO_PAGES = [
    ("about.html", "運営者情報"),
    ("privacy.html", "プライバシーポリシー・免責事項"),
    ("contact.html", "お問い合わせ"),
]


def _e(value: Any) -> str:
    return html.escape(str(value or ""), quote=True)


def footer_links_html(prefix: str = "./") -> str:
    """まとめページ・各ページ共通のフッターリンク。"""
    links = "".join(f'<a href="{prefix}{path}">{_e(label)}</a>' for path, label in INFO_PAGES)
    return f'<nav class="info-links" aria-label="サイト情報">{links}</nav>'


def _contact_methods(persona: dict[str, Any], site: dict[str, Any]) -> str:
    items = []
    form_url = (site.get("contact_form_url") or "").strip()
    if form_url:
        items.append(
            '<li><span class="method-label">お問い合わせフォーム</span>'
            f'<a class="btn" href="{_e(form_url)}" target="_blank" rel="noopener">フォームを開く</a>'
            '<span class="method-note">いちばん確実に届きます。</span></li>'
        )
    threads_url = persona.get("threads_url", "")
    handle = persona.get("threads_handle", "")
    if threads_url:
        items.append(
            '<li><span class="method-label">ThreadsのDM（メッセージ）</span>'
            f'<a class="btn{" btn-sub" if form_url else ""}" href="{_e(threads_url)}" target="_blank" rel="noopener">{_e(handle)} を開く</a>'
            '<span class="method-note">プロフィールの「メッセージ」から送ってください。</span></li>'
        )
    return "".join(items)


def _page(title: str, site: dict[str, Any], body: str, *, current: str) -> str:
    site_title = site.get("title", "転職サービス比較まとめ")
    asp_names = "・".join(site.get("asp_names", []))
    pr_note = f"（{asp_names}）" if asp_names else ""
    links = "".join(
        f'<a href="./{path}"{" aria-current=\"page\"" if path == current else ""}>{_e(label)}</a>'
        for path, label in INFO_PAGES
    )
    return f"""<!DOCTYPE html>
<html lang="ja">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{_e(title)}｜{_e(site_title)}</title>
  <meta name="description" content="{_e(site_title)}の{_e(title)}です。" />
  <meta name="theme-color" content="#0f1b2d" />
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Zen+Kaku+Gothic+New:wght@400;500;700;900&family=Outfit:wght@500;700;800&display=swap" rel="stylesheet" />
  <style>
    :root {{ --bg:#f5f7f6; --surface:#fff; --ink:#0f1b2d; --ink-2:#334155; --muted:#5f6c7b; --line:#e2e8f0; --teal:#0b7a6e; --mint:#e6f7f5; --accent:#e05d19; --accent-2:#f28422; }}
    * {{ box-sizing: border-box; }}
    body {{ margin:0; background:var(--bg); color:var(--ink); font-family:"Zen Kaku Gothic New",-apple-system,BlinkMacSystemFont,"Hiragino Sans","Yu Gothic UI",Meiryo,sans-serif; font-size:15px; line-height:1.85; letter-spacing:.015em; -webkit-text-size-adjust:100%; }}
    a {{ color:var(--teal); }}
    .pr-bar {{ background:#09111f; color:rgba(255,255,255,.82); font-size:11px; text-align:center; padding:6px 14px; letter-spacing:.03em; }}
    .top {{ background:linear-gradient(135deg,#0f1b2d,#13314a); color:#fff; }}
    .top-inner {{ max-width:760px; margin:0 auto; padding:18px 20px 34px; }}
    .brand {{ color:#fff; text-decoration:none; font-weight:800; font-size:14px; display:inline-flex; align-items:center; gap:8px; }}
    .brand-dot {{ width:10px; height:10px; border-radius:50%; background:linear-gradient(135deg,#14b8a6,#5eead4); }}
    .eyebrow {{ display:block; margin-top:26px; font-family:"Outfit",sans-serif; font-size:11.5px; letter-spacing:.16em; color:#5eead4; font-weight:700; }}
    h1 {{ margin:6px 0 0; font-size:26px; line-height:1.4; font-weight:900; }}
    main {{ max-width:760px; margin:-18px auto 0; padding:0 16px 40px; }}
    .card {{ background:var(--surface); border:1px solid var(--line); border-radius:20px; padding:26px 22px; box-shadow:0 4px 12px rgba(15,27,45,.06),0 14px 34px rgba(15,27,45,.07); }}
    h2 {{ font-size:17px; margin:30px 0 8px; padding-left:12px; border-left:4px solid var(--teal); line-height:1.5; }}
    h2:first-child {{ margin-top:0; }}
    p {{ margin:0 0 12px; color:var(--ink-2); }}
    ul, ol {{ margin:0 0 12px; padding-left:1.3em; color:var(--ink-2); }}
    li {{ margin-bottom:4px; }}
    dl.info {{ display:grid; grid-template-columns:8.5em 1fr; margin:0; border-top:1px solid var(--line); }}
    dl.info dt, dl.info dd {{ margin:0; padding:12px 4px; border-bottom:1px solid var(--line); }}
    dl.info dt {{ font-weight:800; color:var(--ink); font-size:13.5px; }}
    dl.info dd {{ color:var(--ink-2); }}
    @media (max-width:520px) {{ dl.info {{ grid-template-columns:1fr; }} dl.info dt {{ border-bottom:0; padding-bottom:0; }} }}
    .career {{ list-style:none; padding:0; margin:0 0 12px; }}
    .career li {{ position:relative; padding:0 0 12px 22px; }}
    .career li::before {{ content:""; position:absolute; left:5px; top:.7em; width:8px; height:8px; border-radius:50%; background:var(--teal); }}
    .career li::after {{ content:""; position:absolute; left:8.5px; top:1.4em; bottom:-.2em; width:1px; background:var(--line); }}
    .career li:last-child::after {{ display:none; }}
    .methods {{ list-style:none; padding:0; margin:0 0 12px; display:grid; gap:12px; }}
    .methods li {{ background:var(--mint); border-radius:16px; padding:16px; display:grid; gap:8px; justify-items:start; }}
    .method-label {{ font-weight:800; color:var(--ink); }}
    .method-note {{ font-size:13px; color:var(--muted); }}
    .btn {{ display:inline-block; background:linear-gradient(135deg,var(--accent-2),var(--accent)); color:#fff; text-decoration:none; font-weight:800; font-size:14px; padding:10px 18px; border-radius:999px; }}
    .btn-sub {{ background:#fff; color:var(--teal); border:1px solid var(--teal); }}
    .note {{ font-size:13px; color:var(--muted); }}
    .back {{ display:inline-block; margin-top:22px; font-weight:800; text-decoration:none; }}
    footer {{ max-width:760px; margin:0 auto; padding:0 20px 40px; font-size:12.5px; color:var(--muted); }}
    .info-links {{ display:flex; flex-wrap:wrap; gap:6px 18px; margin-bottom:10px; }}
    .info-links a {{ color:var(--ink-2); font-weight:700; text-decoration:none; }}
    .info-links a:hover, .info-links a[aria-current] {{ color:var(--teal); text-decoration:underline; }}
  </style>
</head>
<body>
  <div class="pr-bar">PR｜本サイトはアフィリエイト広告{_e(pr_note)}を利用しています</div>
  <header class="top">
    <div class="top-inner">
      <a class="brand" href="./"><span class="brand-dot" aria-hidden="true"></span>{_e(site_title)}</a>
      <span class="eyebrow">SITE INFORMATION</span>
      <h1>{_e(title)}</h1>
    </div>
  </header>
  <main>
    <div class="card">
{body}
      <a class="back" href="./">← 比較まとめページへ戻る</a>
    </div>
  </main>
  <footer>
    <nav class="info-links" aria-label="サイト情報">{links}</nav>
    <p>© {_e(site_title)}</p>
  </footer>
</body>
</html>
"""


def _about_body(persona: dict[str, Any], site: dict[str, Any]) -> str:
    name = persona.get("name", "").split("｜")[0] or "運営者"
    handle = persona.get("threads_handle", "")
    threads_url = persona.get("threads_url", "")
    career = "".join(f"<li>{_e(n)}</li>" for n in persona.get("real_experience_notes", [])[:PUBLIC_CAREER_COUNT])
    asp_names = "・".join(site.get("asp_names", []))
    threads_dd = (
        f'<a href="{_e(threads_url)}" target="_blank" rel="noopener">{_e(handle)}</a>' if threads_url else "—"
    )
    return f"""      <h2>サイト概要</h2>
      <dl class="info">
        <dt>サイト名</dt><dd>{_e(site.get("title", ""))}</dd>
        <dt>URL</dt><dd>{_e(site.get("url", ""))}</dd>
        <dt>運営者</dt><dd>{_e(name)}</dd>
        <dt>Threads</dt><dd>{threads_dd}</dd>
        <dt>開設</dt><dd>{_e(SITE_OPENED)}</dd>
        <dt>お問い合わせ</dt><dd><a href="./contact.html">お問い合わせページ</a>をご覧ください</dd>
      </dl>

      <h2>運営者について</h2>
      <p>{_e(name)}です。自動車の営業から、30歳で未経験のSEに転職し、いまはITコンサルタントとして働いています。転職のたびに迷い、遠回りもしてきました。その経験から「転職で後悔しないための考え方」と「サービスの選び方」を整理して発信しています。</p>
      <ul class="career">{career}</ul>

      <h2>このサイトについて</h2>
      <p>30代を中心に、転職を考えはじめた人が「どの転職サービスを使えばいいか」を自分の状況から選べるように、悩み別・年代別に転職エージェント／転職サービスの特徴を整理した比較サイトです。簡単な質問に答えると、相性のよさそうなサービスがわかる診断も用意しています。</p>

      <h2>掲載・編集の方針</h2>
      <ul>
        <li>各サービスの特徴は、公式サイトや広告主が公開している情報をもとに、運営者が自分の言葉で整理しています。</li>
        <li>掲載順や診断結果は、回答内容と各サービスの対象条件・特徴との相性で決めており、報酬額では決めていません。</li>
        <li>「No.1」「必ず年収が上がる」などの断定・誇大な表現や、根拠を示せない数字は使いません。</li>
        <li>対象年齢・地域など、利用前に知っておきたい注意点もあわせて記載します。</li>
        <li>運営者が利用していないサービスについて、利用したかのような体験談は書きません。</li>
        <li>提携が終了したサービスや情報が古くなったサービスは、掲載を見直します。</li>
      </ul>

      <h2>広告について</h2>
      <p>当サイトはアフィリエイトプログラム{_e(f"（{asp_names}）" if asp_names else "")}に参加しています。掲載リンクから登録・利用があった場合、運営者が報酬を受け取ることがあります。広告を含むページやThreadsの投稿には「PR」と表示しています。</p>
"""


def _privacy_body(persona: dict[str, Any], site: dict[str, Any]) -> str:
    name = persona.get("name", "").split("｜")[0] or "運営者"
    asp_names = "・".join(site.get("asp_names", [])) or "A8.net"
    return f"""      <p>{_e(site.get("title", "当サイト"))}（以下「当サイト」）は、利用者の個人情報を次の方針で取り扱います。</p>

      <h2>個人情報の取得と利用目的</h2>
      <p>当サイトでは、お問い合わせの際に、お名前（ニックネーム可）・ご連絡先・お問い合わせ内容などをお預かりすることがあります。これらは、お問い合わせへの回答と必要なご連絡のためだけに利用し、ほかの目的には利用しません。</p>

      <h2>第三者への提供</h2>
      <p>お預かりした個人情報は、法令にもとづく場合を除き、ご本人の同意なく第三者に提供・開示しません。</p>

      <h2>おすすめ診断の回答について</h2>
      <p>おすすめ診断の回答は、ご利用中のブラウザの中だけで処理しています。回答内容をサーバーに送信したり、保存したりすることはありません。</p>

      <h2>アフィリエイトプログラムとCookieについて</h2>
      <p>当サイトは、第三者配信のアフィリエイトプログラム（{_e(asp_names)}）を利用しています。これらのサービスでは、掲載リンク経由の登録・利用を計測するためにCookie（クッキー）を使用することがあります。Cookieには、お名前・メールアドレス・電話番号など、個人を特定できる情報は含まれません。</p>
      <p>Cookieはブラウザの設定で無効にできます。無効にした場合も当サイトはご覧いただけますが、一部の計測が行われなくなります。</p>

      <h2>アクセス解析・外部サービスについて</h2>
      <p>当サイトでは現在、アクセス解析ツールは使用していません。導入する場合は、このページでお知らせします。</p>
      <p>当サイトはGitHub Pages（GitHub, Inc.）で公開しており、表示用のフォントにGoogle Fontsを利用しています。ページ表示の際、これらのサービスにIPアドレスなどの技術的な情報が送られることがあります。取り扱いは各社のプライバシーポリシーに従います。</p>

      <h2>免責事項</h2>
      <ul>
        <li>掲載している情報は、作成・更新時点で公開されていた情報をもとにしています。正確さには注意していますが、最新性・完全性を保証するものではありません。サービスの内容・対象条件は変わることがあるため、必ず各公式サイトでご確認ください。</li>
        <li>おすすめ診断や掲載内容は、サービス選びの目安です。内定・転職成功・年収アップなどの結果を保証するものではありません。</li>
        <li>当サイトのリンク先（各転職サービス等）でのお取引・トラブルについて、当サイトは責任を負いかねます。お問い合わせは各サービスへお願いします。</li>
        <li>当サイトは求人の紹介・あっせん（職業紹介）は行っていません。</li>
      </ul>

      <h2>著作権・リンクについて</h2>
      <p>当サイトの文章・画像などの無断転載はご遠慮ください。引用の際は出典として当サイトのURLを明記してください。当サイトへのリンクは自由です。</p>

      <h2>改定について</h2>
      <p>本ポリシーは、必要に応じて内容を見直し、このページで改定します。</p>
      <p class="note">制定日：{_e(POLICY_ESTABLISHED)}<br />運営者：{_e(name)}</p>
"""


def _contact_body(persona: dict[str, Any], site: dict[str, Any]) -> str:
    methods = _contact_methods(persona, site)
    return f"""      <p>当サイトへのご意見・掲載内容の誤りのご指摘・広告掲載に関するご連絡などは、次の方法でお送りください。</p>
      <ul class="methods">{methods}</ul>

      <h2>お問い合わせの前に</h2>
      <ul>
        <li>内容を確認のうえ、原則として数日以内に返信します。内容によっては返信できない場合があります。</li>
        <li>当サイトは求人の紹介・あっせんは行っていないため、個別の求人紹介や応募の代行はお受けできません。</li>
        <li>各転職サービスの登録内容・利用状況に関するご質問は、各サービスへ直接お問い合わせください。</li>
        <li>お預かりした情報は、<a href="./privacy.html">プライバシーポリシー</a>にもとづいて取り扱います。</li>
      </ul>

      <h2>広告主・ASPご担当者さまへ</h2>
      <p>掲載内容の修正依頼や表現のご指摘をいただいた場合は、確認のうえ速やかに対応します。</p>
"""


def build_info_pages(persona: dict[str, Any], site: dict[str, Any]) -> list[str]:
    """3ページを書き出し、書き出したファイル名の一覧を返す。"""
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    bodies = {
        "about.html": _about_body(persona, site),
        "privacy.html": _privacy_body(persona, site),
        "contact.html": _contact_body(persona, site),
    }
    written = []
    for path, label in INFO_PAGES:
        (DOCS_DIR / path).write_text(_page(label, site, bodies[path], current=path), encoding="utf-8")
        written.append(path)
    return written
