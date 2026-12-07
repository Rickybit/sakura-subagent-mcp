"""設定（.env）の探索と読み込み。

パッケージとしてインストールされるとソースはキャッシュ側に置かれるため、
`.env` はスクリプトの隣ではなく次の順で探します（最初に見つかったものを使用）。

1. 環境変数 `SAKURA_ENV_FILE` で指定されたファイル
2. カレントディレクトリの `.env`
3. `$XDG_CONFIG_HOME/sakura-subagent-mcp/.env`（未設定なら `~/.config/sakura-subagent-mcp/.env`）

環境変数 `SAKURA_AI_TOKEN` / `SAKURA_AI_BASE_URL` / `SAKURA_AI_MODEL` が設定されていれば、
`.env` の値より優先されます。
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

APP_NAME = "sakura-subagent-mcp"
DEFAULT_BASE_URL = "https://api.ai.sakura.ad.jp/v1"
DEFAULT_MODEL = "preview/DeepSeek-V4.1-Flash-1017"


def user_config_env_file() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or "~/.config"
    return Path(base).expanduser() / APP_NAME / ".env"


def env_file_candidates() -> list[Path]:
    explicit = os.environ.get("SAKURA_ENV_FILE")
    if explicit:
        return [Path(explicit).expanduser()]
    return [Path.cwd() / ".env", user_config_env_file()]


def find_env_file() -> Path | None:
    for candidate in env_file_candidates():
        if candidate.is_file():
            return candidate
    return None


def parse_dotenv_file(env_path: Path) -> dict[str, str]:
    """シンプルな .env パーサー（KEY=VALUE 形式、# コメント、前後のクォートに対応）。"""
    values: dict[str, str] = {}
    if not env_path.is_file():
        return values
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if key:
            values[key] = value
    return values


@dataclass(frozen=True)
class Settings:
    token: str
    base_url: str
    model: str
    env_file: Path | None


def load_settings(model_override: str | None = None) -> Settings:
    """環境変数と .env から設定を読み込む（呼ぶたびに .env を読み直す）。"""
    env_file = find_env_file()
    dotenv_vals = parse_dotenv_file(env_file) if env_file else {}

    def pick(key: str, default: str = "") -> str:
        return (os.environ.get(key) or dotenv_vals.get(key) or default).strip()

    return Settings(
        token=pick("SAKURA_AI_TOKEN"),
        base_url=pick("SAKURA_AI_BASE_URL", DEFAULT_BASE_URL),
        model=(model_override or "").strip() or pick("SAKURA_AI_MODEL", DEFAULT_MODEL),
        env_file=env_file,
    )


def missing_token_message() -> str:
    searched = "\n".join(f"  - {p}" for p in env_file_candidates())
    return (
        "SAKURA_AI_TOKEN が未設定です。環境変数で指定するか、次のいずれかの .env に "
        "SAKURA_AI_TOKEN=<UUID>:<シークレット> を設定してください。\n" + searched
    )
