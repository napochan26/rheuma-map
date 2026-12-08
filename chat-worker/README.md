# AIチャット（専門医さがしアシスタント）

サイト右下の「AIに相談して探す」ボタンから開くチャットです。利用者の希望（地域・駅・専門・資格・病院の規模など）を聞き取り、サイトの掲載データだけを検索して医療機関を案内します。診断や治療の助言はしません。

## しくみ

```
ブラウザ（GitHub Pages のサイト）
   │  質問（POST /chat）
   ▼
Cloudflare Worker（このフォルダ）… APIキーを預かる中継サーバー。回数制限・送信元チェック
   │  Claude API（tool use）
   ▼
Claude … search_facilities / find_station の道具で map.json・stations.json を検索して回答
```

- `src/index.js` … 中継サーバー本体（送信元チェック、1分6回までの回数制限、Claude との検索ループ）
- `src/tools.js` … 掲載データの検索（都道府県・市区町村・駅からの距離・資格・指導医・認定施設・病床数・病院機能）
- `ui/chat-block.html` … チャット画面（CSS は `#aic-css` と `.aic-*` にまとめてあり、サイト全体の色変数を使う）
- `ui/apply_chat.py` … 上の画面を `site/template.html` に組み込む（何度実行しても同じ結果）
- `.github/workflows/chat-worker.yml` … main に変更が入ると Cloudflare に自動で公開

## 設定（最初の1回）

GitHub の Settings → Secrets and variables → Actions に次を登録すると、自動で公開されます。

| 名前 | 中身 |
|---|---|
| `CLOUDFLARE_API_TOKEN` | Cloudflare の API トークン（テンプレート「Edit Cloudflare Workers」） |
| `ANTHROPIC_API_KEY` | Claude Console で作った API キー |
| `CLOUDFLARE_ACCOUNT_ID` | 任意。トークンが複数アカウントにまたがるときだけ |

公開後に表示される URL（`https://smap-chat.<名前>.workers.dev`）を、
`python3 chat-worker/ui/apply_chat.py site/template.html <URL>` でサイトに組み込みます。URL が空のあいだはボタンは表示されません。

## 変更できる設定（wrangler.toml）

- `MODEL` … `claude-opus-5-5`（高品質）または `claude-haiku-5-5`（低コスト）
- `EFFORT` … 考える深さ（`low` 推奨）
- `ALLOWED_ORIGINS` … チャットを使えるサイトの URL（カンマ区切り）
- `[[ratelimits]]` … 同じ接続元からの回数制限

費用の上限は Claude Console の「Limits」で月の上限額を設定してください。

## テスト

```
cd chat-worker && npm ci && npm test
```
（Claude API を呼ばず、偽のサーバーで検索ループと送信元チェックを確認します）
