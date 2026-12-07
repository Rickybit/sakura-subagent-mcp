# AGENTS.md

このファイルは、コーディングエージェント（Claude Code、Codex CLI、Gemini CLI、Cursor、Antigravity など）向けの指示書です。

- 利用者がこのリポジトリを渡して「設定して」と頼んだときは、**セットアップ手順**に従ってください。
- このリポジトリのコードを変更するときは、**開発ルール**に従ってください。

## セットアップ手順

ゴールは、利用者が使っている MCP クライアントに `sakura-subagent-mcp` を登録し、利用者がトークンを書き込むだけで使える状態にすることです。リポジトリをクローンする必要はありません。サーバーは `uvx` が GitHub から直接取得して起動します。

### 守ること

- **トークンを扱わないでください。** トークンを会話に貼るよう求めず、トークンの値を読んだり、表示したり、ログに残したりしないでください。トークンは利用者が自分でファイルに書き込みます。
- **既存の設定を消さないでください。** 設定ファイルを編集する前にバックアップを取り、`mcpServers` などの既存の項目は残したまま追記してください。
- **インストールは確認してから行ってください。** uv が入っていないときは、インストールコマンドを示して利用者の了承を得てから実行してください。

### 1. uv を確認する

```bash
uvx --version
```

見つからなければ、利用者の了承を得てから uv をインストールします（https://docs.astral.sh/uv/getting-started/installation/ ）。

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

インストール後は、`uvx` の絶対パスを `command -v uvx` で調べておきます（macOS / Linux では通常 `~/.local/bin/uvx`）。GUI アプリのクライアントには、この絶対パスを設定します。

### 2. サーバーが起動することを確かめる

トークンがなくても確認できます。

```bash
printf '%s\n' '{"jsonrpc":"2.0","id":1,"method":"tools/list"}' | uvx --from git+https://github.com/Rickybit/sakura-subagent-mcp sakura-subagent-mcp
```

出力に `sakura_deepseek_ask` と `sakura_deepseek_subagent` が含まれていれば成功です。リポジトリにアクセスできないというエラーが出たら、利用者に GitHub の認証（`gh auth login` など）を頼んでください。

### 3. トークンの置き場所を用意する

`~/.config/sakura-subagent-mcp/.env` を用意します。**ファイルがすでにあるときは中身を読まず、上書きもしないでください。**

```bash
mkdir -p ~/.config/sakura-subagent-mcp
[ -e ~/.config/sakura-subagent-mcp/.env ] || printf '# さくらのAI Engine のアカウントトークン（<UUID>:<シークレット> 形式）\nSAKURA_AI_TOKEN=\n' > ~/.config/sakura-subagent-mcp/.env
chmod 600 ~/.config/sakura-subagent-mcp/.env
```

### 4. MCP クライアントに登録する

利用者が使っているクライアントに登録します。どれか分からなければ利用者に尋ねてください。あなた自身がクライアントなら、まずあなた自身に登録します。サーバー名は `sakura` とし、同じ名前の項目がすでにあれば上書きせずに利用者に確認してください。

起動コマンドはどのクライアントでも共通です。

- command: `uvx`（GUI アプリでは手順1で調べた絶対パス）
- args: `["--from", "git+https://github.com/Rickybit/sakura-subagent-mcp", "sakura-subagent-mcp"]`

| クライアント | 登録方法 |
| --- | --- |
| Claude Code | `claude mcp add --scope user sakura -- uvx --from git+https://github.com/Rickybit/sakura-subagent-mcp sakura-subagent-mcp` |
| Claude Desktop | `~/Library/Application Support/Claude/claude_desktop_config.json`（Windows は `%APPDATA%\Claude\claude_desktop_config.json`）の `mcpServers` |
| Cursor | `~/.cursor/mcp.json` の `mcpServers` |
| Gemini CLI | `~/.gemini/settings.json` の `mcpServers` |
| Antigravity | MCP 設定（`mcp_config.json`）の `mcpServers` |
| Codex CLI | `~/.codex/config.toml` の `[mcp_servers.sakura]`（`command` と `args` を上と同じ値で） |

`mcpServers` に追加する項目の例です。

```json
"sakura": {
  "command": "uvx",
  "args": ["--from", "git+https://github.com/Rickybit/sakura-subagent-mcp", "sakura-subagent-mcp"]
}
```

トークンは手順3のファイルから読み込まれるので、`env` 欄は不要です。

### 5. 利用者に伝える

最後に、次の2点を利用者に伝えて終了します。

1. `~/.config/sakura-subagent-mcp/.env` を開き、`SAKURA_AI_TOKEN=` のあとにさくらのAI Engine のアカウントトークン（`<UUID>:<シークレット>`）を書いて保存すること。
2. MCP クライアントを再起動すること（トークンを書き換えたときは再起動不要）。

利用者がトークンを書いたと言ったら、次のコマンドで疎通を確認できます。トークンの値は表示されません。

```bash
uvx --from git+https://github.com/Rickybit/sakura-subagent-mcp sakura-subagent --no-stream "OKとだけ返して"
```

`設定エラー: SAKURA_AI_TOKEN が未設定です` と出たら、ファイルの保存場所と書き方を利用者に確認してもらってください。`HTTP 401` ならトークンの値が誤っています。

## 開発ルール

- 実行時の依存は増やさず、Python 標準ライブラリだけで書いてください（`dependencies = []` のまま）。
- MCP ツール名 `sakura_deepseek_ask` / `sakura_deepseek_subagent` は、既存の設定との互換のため変えないでください。
- MCP サーバーの標準出力は JSON-RPC 専用です。ログや警告は標準エラー出力に書いてください。
- 変更したらテストを実行してください。テストはネットワークを使いません。

  ```bash
  uv run python -m unittest discover -s tests
  ```

- `.env` やトークンをコミットしないでください（`.gitignore` 済み）。
- 構成と各モジュールの役割は README.md の「開発」を参照してください。
