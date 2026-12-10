# Threads × 転職アフィリエイト 自動投稿 ＋ 比較まとめページ自動更新

30代転職経験者ペルソナの転職専用Threadsアカウント向け。既存の楽天アカウント（`threads-rakuten-autopost`）とは
フォルダ・`.env`・Threadsアプリ・GitHubリポジトリをすべて分けて運用します。Python標準ライブラリのみで動きます。

## 毎日の流れ（Windowsタスクスケジューラ ＋ Claude Code）

| 時間 | 内容 |
|---|---|
| 朝 7:30〜8:00 | リンクなしの共感・キャリア気づきポスト（`prompts/morning.md`） |
| 夜 21:00〜22:00 | `PR｜` 付きの悩み解決ポスト → 数秒後に返信コメントでまとめページURL（`prompts/night.md`） → `docs/index.html` 更新・push |

`scripts/run_slot.ps1` が `claude -p` を起動し、下の固定コマンドだけを許可して投稿させます。

```
朝: python src/cli.py pick-morning-topic
    python src/cli.py post --post-type empathy --from-topic --text-file data/morning_draft.txt [--dry-run]
夜: python src/cli.py pick-offer
    python src/cli.py post --post-type offer --from-offer --text-file data/night_draft.txt --reply-link [--dry-run]
```

## 導線（2クッション型）

- **パターンA（基本）**：メイン投稿（PR表記・リンクなし）→ 返信コメント（まとめページの該当サービス `#アンカー`）→ まとめページ内のASP公式リンク
- **パターンB**：`"allow_sns_direct_link": true` の案件だけ、返信コメントに公式アフィリエイトリンクを直接載せる（ASPの掲載条件を必ず確認）

## 自動ガード

| ガード | 内容 |
|---|---|
| ステマ規制 | 案件投稿・返信コメントの1行目に「PR」か「広告」がなければブロック |
| URL | メイン投稿にURLがあればブロック（返信コメントのURLはまとめページ or 直リンク許可案件のみ） |
| NGワード | `topics.json` の `ng_words.common`（全投稿）・`ad_only`（広告投稿）・案件ごとの `ng_words`。全角/半角の揺れも検出 |
| 虚偽体験談 | `persona.used_offer_ids` にない案件で「使ってみた」「おかげで内定」等があればブロック |
| ローテーション | 同じ案件は7日間（`rotation.offer_cooldown_days`）再登場させない。カテゴリも連続させない |
| 連投防止 | 同じ種別の投稿が6時間以内にあればスキップ |
| ダミー案件 | `is_dummy: true` の案件は本番投稿・公開pushをブロック |
| 文字数 | 480文字まで |

## 主なファイル

- `config/topics.json`：ペルソナ・サイト情報・カテゴリ（悩みテーマ）・朝の共感テーマ・NGワード
- `config/offer_queue.json`：転職案件マスター（非公開。未作成の間は `offer_queue.example.json` のダミー案件を使う）
- `src/cli.py`：統合CLI（doctor / init-token / refresh-token / pick-morning-topic / pick-offer / build-site / post）
- `src/threads_client.py`：Threads API（2段階投稿・返信・トークン自動更新）と投稿文バリデーション
- `src/offers.py`：案件ローテーション・テーマ選択
- `src/link_page_builder.py`：比較まとめページ `docs/index.html` の生成と `git push`
- `prompts/`：定期実行で Claude Code に渡す手順書
- `scripts/run_slot.ps1`・`scripts/register_tasks.ps1`：定期実行と登録
- `tests/test_core.py`：バリデーション・ローテーションのテスト（`python -m unittest discover tests`）

## セットアップ

1. 転職用Threadsアカウントを作成し、Meta for Developersでアプリ作成 → `threads_basic`・`threads_content_publish`・`threads_manage_replies` を追加 → テスター追加・承認 → ユーザートークン生成ツールで長期トークンを発行
2. `.env.example` を `.env` にコピーして `THREADS_ACCESS_TOKEN` を入れ、発行日時を記録して接続確認
   ```powershell
   python src/cli.py init-token --mark-issued
   python src/cli.py doctor
   ```
3. `config/topics.json` の `persona`（表示名・ハンドル・URL・**実際の転職経験** `real_experience_notes`）と `site.url` を設定
4. `config/offer_queue.json` に掲載する案件を登録する（形式は `offer_queue.example.json` と同じ）。提携が承認された案件から `affiliate_url` を設定する
5. ドライランで確認
   ```powershell
   python src/cli.py pick-offer
   python src/cli.py post --post-type offer --from-offer --text-file data/night_draft.txt --reply-link --dry-run
   python src/cli.py build-site
   ```
6. 定期実行を登録（Claude Code CLI の `claude` コマンドが必要）
   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\register_tasks.ps1
   ```
   手動テスト：`scripts\run_slot.ps1 -Slot night -IgnoreWindow`。ログは `logs/` に残ります。

## 案件データの書き方（`config/offer_queue.json`）

`offer_queue.example.json` と同じ形式です。`strengths`・`target_audience`・`cautions` は公式サイト等の公開情報だけで書いてください（投稿文はこれ以外の実績・数字を書かない設定です）。
ASPの公式バナー／テキストリンクのHTMLは `banner_html` に貼ると、まとめページに無改変で表示されます。

追加の項目：

| 項目 | 内容 |
|---|---|
| `service_type` | サービスのタイプ（例：総合型エージェント、スカウト型）。カードと比較表に表示 |
| `area` | 対象エリアの目安。カード・比較表・診断結果に表示 |
| `tags` | 特徴タグ（`config/topics.json` の `offer_tags` のID）。診断の加点に使う |
| `exclude` | 診断で候補から外す条件。例 `{"age": ["40s"]}`、`{"job": ["sales", "office"]}`。キーは診断の質問ID、値は選択肢の `value` で、1つのルール内の条件がすべて一致したら外す |
| `partner_status` / `internal_note` | 提携状況と報酬などのメモ（ページには出さない） |

`affiliate_url` が空の案件は「提携前」として、まとめページには掲載し（ボタンは「公式リンクは準備中です」）、Threadsでは紹介しません。提携が承認されたら、ASPで発行したリンクを `affiliate_url` に入れてください。
