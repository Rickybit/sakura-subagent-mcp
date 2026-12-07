# さくらのAI Engine — DeepSeek-V4.1-Flash-1017 利用環境 & Antigravity MCP

[さくらのAI Engine 利用手順（4. トークンのテスト）](https://manual.sakura.ad.jp/cloud/ai-engine/02-howto.html#id10) に準拠して、**DeepSeek-V4.1-Flash-1017**（モデルID: `preview/DeepSeek-V4.1-Flash-1017`）を CLI および **Antigravity の MCP サブエージェント**として利用する構成です。外部パッケージ不要（Python 3 標準ライブラリと `curl` のみ）で動作します。

## 1. トークン設定

`.env.example` を `.env` にコピーし、さくらのAI Engine で発行したアカウントトークン（`<UUID>:<シークレット>` 形式）を設定します。

```bash
cp .env.example .env
```

`.env`:
```env
SAKURA_AI_TOKEN=<UUID>:<シークレット>
SAKURA_AI_BASE_URL=https://api.ai.sakura.ad.jp/v1
SAKURA_AI_MODEL=preview/DeepSeek-V4.1-Flash-1017
```

> - `.env` は `.gitignore` に登録済みです。
> - MCP サーバー（`mcp_server.py`）はツール実行のたびに `.env` を読み込むため、**トークン記入後に MCP を再起動しなくてもすぐ反映されます**。

## 2. Antigravity MCP サブエージェントとしての利用

グローバルプラグイン `~/.gemini/config/plugins/sakura-deepseek/` として登録済みです。Antigravity から以下の2つの MCP ツールとして呼び出せます。

- **`sakura_deepseek_ask`**: 質問・コードレビュー・セカンドオピニオン・下書き生成（`session_id` による複数ターン継続、`files` によるファイル添付、`model` でのモデル切替対応）
- **`sakura_deepseek_subagent`**: `cwd` 内のファイルを自律的に調査（`mode: "readonly"`）・編集（`mode: "edit"`）する Function Calling ループ付きサブエージェント（ワークスペース外および `.git` / `.env` へのアクセスは保護のためブロック）

主な対応モデルID（`model` 引数または `.env` の `SAKURA_AI_MODEL` で切り替え可能）：
- DeepSeek V4.1: `preview/DeepSeek-V4.1-Flash-1017`（既定）
- GLM 5.3: `preview/GLM-5.3-Flash`

チャットで「DeepSeek V4.1 にこのコードをレビューさせて」「GLM 5.3 サブエージェントにこのリポジトリを調査させて」のように依頼するだけで呼び出せます。

## 3. 疎通テスト（curl）

```bash
./test_token.sh "こんにちは！"
```

## 4. CLI の使い方（`sakura_deepseek.py`）

```bash
# 単発プロンプト（ストリーミング出力）
python3 sakura_deepseek.py "DeepSeek-V4.1の特徴を3行で教えて"

# 対話チャットモード（引数なし）
python3 sakura_deepseek.py

# 思考過程 (reasoning) も表示する
python3 sakura_deepseek.py --show-reasoning "素数判定のPythonコードを書いて"

# 画像を入力する（マルチモーダル対応）
python3 sakura_deepseek.py -i ./sample.png "この画像の内容を説明して"

# 生のJSONレスポンスを確認する
python3 sakura_deepseek.py --raw "こんにちは！"
```

## 注意点

- Reasoning（思考）が有効なモデルでは `reasoning` と `content` の両方が `max_tokens` を消費するため、デフォルトを `4096` に設定しています（`finish_reason: "length"` の場合は自動で警告を出します）。
