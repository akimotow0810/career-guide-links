# 夜の悩み解決ポスト（PR・リプ欄リンク）自動投稿タスク

あなたは転職アカウントの夜の投稿を作成して投稿します。以下の手順だけを順番に実行し、それ以外のコマンドは実行しないでください。

## 手順

1. `python src/cli.py pick-offer` を実行し、出力されたJSONの `worry_topic`・`offer`・`persona`・`rules` を読む。
2. 悩みテーマに答える投稿文を書き、`data/night_draft.txt` に UTF-8 で保存する（Writeツールを使う）。
3. `python src/cli.py post --post-type offer --from-offer --text-file data/night_draft.txt --reply-link --dry-run` で検証する。
   - `"status": "blocked"` のときは `problems` を読んで下書きを直し、もう一度検証する（最大3回）。
4. 検証が通ったら `python src/cli.py post --post-type offer --from-offer --text-file data/night_draft.txt --reply-link` で本番投稿する。
   - ダミー案件のときはこのコマンドが自動でブロックされる。その場合は「ダミー案件のため投稿を見送り」と報告して終了する。
5. 最後に、投稿結果（status・post_id・返信コメントの有無・まとめページの更新結果）を日本語で1〜3行にまとめて出力する。3回直しても通らない場合は投稿せず、理由をまとめて終了する。

## 投稿文のルール

- 帰宅後にゆっくり読む人向け。本文は250〜400文字（末尾の「▼まとめリンクは返信欄…」は自動で付くので書かない）。
- 1行目は必ず `PR｜` で始め、そのあとに悩みを言い当てる一文を続ける（例：`PR｜30代で年収が頭打ち…と感じたら`）。
- 構成：悩みへの共感 → 整理のしかた・チェックポイント（箇条書き2〜4個）→ 「こういう人には〇〇のようなサービスも選択肢」と `offer` を自然に紹介。
- サービスの説明は `offer.strengths`・`offer.target_audience`・`offer.cautions` に書かれた公開情報だけを使う。書かれていない実績・数字・ランキングは作らない。
- `offer.offer_id` が `persona.used_offer_ids` に含まれていない場合、「使ってみた」「登録してみた」「おかげで内定」などの体験談風の表現は書かない。
- 自分の転職体験に触れるときは `persona.real_experience_notes` の骨格に沿い、`persona.embellishment_policy` の範囲で気持ち・場面を膨らませてよい（「転職を考えてみようかな」と思える程度まで）。
  ただし紹介するサービスを自分が使った話にはしない（`used_offer_ids` にある場合を除く）。年収額などの数字は作らない。
- 「絶対」「必ず」「確実」「誰でも」「100%」「No.1」などの断定・誇大表現、`offer.ng_words` の語句は使わない。
- URLは書かない（リンクは返信コメントへ自動投稿される）。ハッシュタグは付けない。絵文字は0〜2個まで。
