# sakura-subagent-mcp

> [!IMPORTANT]
> **非公式プロジェクトです。** さくらインターネット株式会社とは関係がなく、同社による公式のサポートや保証はありません。
> 「さくらのAI Engine」はさくらインターネット株式会社が提供するサービスです。利用にあたっては同サービスの利用規約・料金体系に従ってください。

[さくらのAI Engine](https://manual.sakura.ad.jp/cloud/ai-engine/02-howto.html) で提供されるモデル（DeepSeek-V4.1-Flash、GLM-5.3-Flash など）を、MCP 対応のコーディングエージェントから**サブエージェント**として呼び出すための Stdio MCP サーバーと CLI です。

- 外部の依存はなく、Python 標準ライブラリのみで動作します。
- uv / uvx に対応しており、`uvx` の一行で起動でき、仮想環境やパスの管理が不要です。
- MCP ツールは質問・レビュー用の `sakura_deepseek_ask` と、ワークスペースを自分で調べて編集もできる `sakura_deepseek_subagent` の2つです。
- CLI も付いており、`sakura-subagent` コマンドでターミナルから直接チャットできます。

## エージェントに設定してもらう

コーディングエージェント（Claude Code、Codex CLI、Gemini CLI など）に、このリポジトリの URL を渡して次のように頼んでください。

```text
https://github.com/Rickybit/sakura-subagent-mcp の AGENTS.md に従って、sakura-subagent-mcp を設定して
```

エージェントは [AGENTS.md](AGENTS.md) の手順に従い、uv の確認から MCP クライアントへの登録までを行います。利用者が行うのは、最後に案内されるファイル（`~/.config/sakura-subagent-mcp/.env`）にトークンを書き込むことだけです。AGENTS.md では、トークンを尋ねたり読んだりしないようエージェントに指示しています。

手動で設定する場合は、このあとの手順に従ってください。

## 必要なもの

- [uv](https://docs.astral.sh/uv/)（Python 3.10 以上は uv が用意します）
- さくらのAI Engine のアカウントトークン（`<UUID>:<シークレット>` 形式）

## 1. トークンを設定する

`.env` は次の順で探し、最初に見つかったものを使います。

1. 環境変数 `SAKURA_ENV_FILE` で指定したファイル
2. カレントディレクトリの `.env`
3. `~/.config/sakura-subagent-mcp/.env`（`XDG_CONFIG_HOME` が設定されていればその下）

MCP サーバーとして使う場合は、3 のユーザー設定に置くのがおすすめです。どのクライアントから起動しても同じトークンが使われます。

```bash
mkdir -p ~/.config/sakura-subagent-mcp
cat > ~/.config/sakura-subagent-mcp/.env <<'EOF'
SAKURA_AI_TOKEN=<UUID>:<シークレット>
EOF
chmod 600 ~/.config/sakura-subagent-mcp/.env
```

| 変数 | 必須 | 既定値 | 説明 |
| --- | --- | --- | --- |
| `SAKURA_AI_TOKEN` | ✓ | — | アカウントトークン（`<UUID>:<シークレット>`） |
| `SAKURA_AI_BASE_URL` | | `https://api.ai.sakura.ad.jp/v1` | OpenAI 互換エンドポイント |
| `SAKURA_AI_MODEL` | | `preview/DeepSeek-V4.1-Flash-1017` | 既定のモデル ID |
| `SAKURA_ENV_FILE` | | — | `.env` の場所を明示する |

- 環境変数が設定されていれば `.env` の値より優先されます。MCP クライアントの `env` 欄にトークンを直接書くこともできます。
- MCP サーバーはツール実行のたびに `.env` を読み直すため、トークンを書き換えても再起動は不要です。
- カレントディレクトリの `.env` が優先されるため、作業中のプロジェクトの `.env` に `SAKURA_AI_*` があるとそちらが使われます。

## 2. MCP クライアントに登録する

起動コマンドは次のとおりです（どのクライアントでも共通）。

```bash
uvx --from git+https://github.com/Rickybit/sakura-subagent-mcp sakura-subagent-mcp
```

> [!TIP]
> - Claude Desktop など GUI アプリからは `uvx` にパスが通っていないことがあります。その場合は `which uvx` で調べた絶対パス（例: `/Users/you/.local/bin/uvx`）を `command` に書いてください。
> - 毎回 GitHub を見に行かせたくない場合は `uv tool install git+https://github.com/Rickybit/sakura-subagent-mcp` でインストールし、`command` を `sakura-subagent-mcp` にします。更新は `uv tool upgrade sakura-subagent-mcp` です。

### Claude Code

```bash
claude mcp add --scope user sakura -- uvx --from git+https://github.com/Rickybit/sakura-subagent-mcp sakura-subagent-mcp
```

### Claude Desktop

`~/Library/Application Support/Claude/claude_desktop_config.json`（Windows は `%APPDATA%\Claude\claude_desktop_config.json`）

```json
{
  "mcpServers": {
    "sakura": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/Rickybit/sakura-subagent-mcp", "sakura-subagent-mcp"]
    }
  }
}
```

### Gemini CLI

`~/.gemini/settings.json`

```json
{
  "mcpServers": {
    "sakura": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/Rickybit/sakura-subagent-mcp", "sakura-subagent-mcp"]
    }
  }
}
```

### Antigravity

MCP 設定（`mcp_config.json`）に追加します。

```json
{
  "mcpServers": {
    "sakura": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/Rickybit/sakura-subagent-mcp", "sakura-subagent-mcp"]
    }
  }
}
```

### Codex CLI

`~/.codex/config.toml`

```toml
[mcp_servers.sakura]
command = "uvx"
args = ["--from", "git+https://github.com/Rickybit/sakura-subagent-mcp", "sakura-subagent-mcp"]
```

### `.env` の場所をクライアント側で指定する場合

ユーザー設定（`~/.config/sakura-subagent-mcp/.env`）以外に置いたときは、`env` で `SAKURA_ENV_FILE` を渡します。

```json
"env": { "SAKURA_ENV_FILE": "/path/to/.env" }
```

## 3. 提供ツール

ツール名は既存の設定との互換のため `sakura_deepseek_*` ですが、`model` 引数で GLM など他のモデルも指定できます。

### `sakura_deepseek_ask`

質問、コードレビュー、セカンドオピニオン、下書き生成に使います。

| 引数 | 説明 |
| --- | --- |
| `prompt`（必須） | 送る指示や質問 |
| `system` | system プロンプト |
| `files` | 内容を添付するローカルファイルのパス（配列） |
| `session_id` / `reset_session` | 会話を続けるためのセッション ID と、その履歴のリセット。履歴は直近 20 往復まで保持し、それより古い往復は捨てます。履歴は MCP サーバーのプロセスメモリ上にあり、再起動すると消えます |
| `model` | モデル ID の上書き |
| `temperature` / `max_tokens` | 既定は `0.7` / `16384`。`max_tokens` の上限は `32000`（思考トークンも含む） |
| `include_reasoning` | モデルの思考過程（reasoning）も返す |

### `sakura_deepseek_subagent`

`cwd` の中だけを対象に、ファイルの一覧・読み取り・検索を自分で繰り返して調べ、結果を報告します。`mode: "edit"` ではファイルの作成・編集もします。

| 引数 | 説明 |
| --- | --- |
| `task`（必須） | 依頼内容と期待する出力 |
| `cwd`（必須） | 作業対象ディレクトリの絶対パス |
| `mode` | `readonly`（既定）または `edit` |
| `max_steps` | ツール呼び出しの上限（既定 12、最大 25） |
| `system` / `model` / `temperature` / `max_tokens` / `include_reasoning` | `ask` と同様（`temperature` の既定は `0.3`） |

### 主なモデル ID

| モデル | ID |
| --- | --- |
| DeepSeek V4.1 Flash（既定） | `preview/DeepSeek-V4.1-Flash-1017` |
| GLM 5.3 Flash | `preview/GLM-5.3-Flash` |

エージェントには「DeepSeek V4.1 にこのコードをレビューさせて」「GLM 5.3 のサブエージェントにこのリポジトリを調査させて」のように頼めば呼び出されます。

## 4. CLI（`sakura-subagent`）

```bash
# インストールせずに実行
uvx --from git+https://github.com/Rickybit/sakura-subagent-mcp sakura-subagent "DeepSeek-V4.1の特徴を3行で教えて"

# 対話モード（引数なし）。/clear で履歴を消去、exit で終了
sakura-subagent

# 思考過程も表示
sakura-subagent --show-reasoning "素数判定のPythonコードを書いて"

# 画像を添付（マルチモーダル対応モデル）
sakura-subagent -i ./sample.png "この画像の内容を説明して"

# モデルを切り替える / 生の JSON を見る
sakura-subagent -m preview/GLM-5.3-Flash "こんにちは！"
sakura-subagent --raw "こんにちは！"
```

## 5. 疎通テスト（curl）

[さくらのAI Engine 利用手順（4. トークンのテスト）](https://manual.sakura.ad.jp/cloud/ai-engine/02-howto.html#id10) と同じリクエストを curl で送ります。

```bash
./scripts/test_token.sh "こんにちは！"
```

## 開発

```bash
git clone https://github.com/Rickybit/sakura-subagent-mcp.git
cd sakura-subagent-mcp
cp .env.example .env   # トークンを記入

uv run sakura-subagent "こんにちは！"
uv run sakura-subagent-mcp   # Stdio MCP サーバー（標準入力で JSON-RPC を待ち受け）

uv run python -m unittest discover -s tests   # テスト（ネットワーク不要）
```

手元のコードを MCP クライアントから使うときは、起動コマンドを次のようにします（コードの変更がすぐ反映されます）。

```json
{
  "command": "uv",
  "args": ["run", "--directory", "/path/to/sakura-subagent-mcp", "sakura-subagent-mcp"]
}
```

```text
.
├── pyproject.toml
├── src/sakura_subagent_mcp/
│   ├── config.py   # .env の探索と設定の読み込み
│   ├── client.py   # さくらのAI Engine API クライアント
│   ├── cli.py      # sakura-subagent コマンド
│   └── server.py   # MCP サーバー（sakura-subagent-mcp コマンド）
├── tests/          # unittest（標準ライブラリのみ）
└── scripts/test_token.sh
```

## 注意点

- 既定のモデルを含め、名前が `preview/` で始まるモデルは、さくらのAI Engine 側で仕様が予告なく変わったり、提供が終わったりすることがあります。使えなくなったときは、`SAKURA_AI_MODEL`（または `model` 引数）でほかのモデルに切り替えてください。
- reasoning（思考）が有効なモデルでは、思考と回答の両方が `max_tokens` を消費します。既定 16,384・上限 32,000（API のモデル上限）で、思考トークンも含みます。`finish_reason: "length"` で打ち切られたときは警告を出します。
- さくらのAI Engine は1リクエストの処理を約5分で打ち切ります。クライアントは 310 秒待ちます。長い生成は `max_tokens` に達する前に切れることがあります。
- HTTP 429（レート制限）や 502/503/504 は、最大3回まで間隔を空けて自動で再試行します（`Retry-After` ヘッダがあれば従います）。
- モデルが思考だけで終わり回答が空になることがあります。CLI は警告を出し、MCP ツールは「(content が空でした)」と返します。
- `sakura_deepseek_subagent` は `cwd` の外、`.git`、`.env` / `.env.*`（`.env.example` などを除く）にはアクセスしません。ただし `mode: "edit"` ではモデルの判断でファイルを書き換えるため、Git で管理されたディレクトリで使ってください。
- `sakura_deepseek_ask` の `files` は、MCP サーバーのプロセスが読めるファイルなら `cwd` に関係なく添付できます（`.env` 系は除く）。
## 利用上の注意

さくらのAI Engine の利用には、さくらインターネットの[AI Engine サービス約款](https://www.sakura.ad.jp/corporate/agreement/)と基本約款が適用されます。このツールを使うときは、次の点に注意してください。

- トークンは自分のものを自分の環境で使ってください。約款では、トークンを第三者に使わせることや、承諾なくサービスを第三者に利用させることが禁止されています。1つのトークンで複数の人が使えるサーバーとして運用しないでください。
- プロンプト、`files` で添付したファイル、サブエージェントが読んだファイルの内容は、さくらのAI Engine に送信されます。約款では、入力は学習に使われず第三者にも提供されないとされていますが、保守のために一定期間保存される場合があります。個人情報や機密情報を送るかどうかは、利用者の責任で判断してください。
- モデルの出力や、`mode: "edit"` でのファイルの書き換えによって生じた結果は、利用者の責任です。このツールは MIT ライセンスで、無保証で提供されます。

## ライセンス

[MIT](LICENSE)
