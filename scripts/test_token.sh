#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

_ENV_TOKEN="${SAKURA_AI_TOKEN:-}"
_ENV_BASE_URL="${SAKURA_AI_BASE_URL:-}"
_ENV_MODEL="${SAKURA_AI_MODEL:-}"

# .env の探索順は Python 側と同じ: SAKURA_ENV_FILE → カレントの .env → ~/.config/sakura-subagent-mcp/.env
# （加えて、このスクリプトのあるリポジトリ直下の .env も探す）
ENV_FILE=""
if [[ -n "${SAKURA_ENV_FILE:-}" ]]; then
  ENV_FILE="${SAKURA_ENV_FILE/#\~/$HOME}"
else
  for candidate in "${PWD}/.env" "${XDG_CONFIG_HOME:-$HOME/.config}/sakura-subagent-mcp/.env" "${REPO_ROOT}/.env"; do
    if [[ -f "${candidate}" ]]; then
      ENV_FILE="${candidate}"
      break
    fi
  done
fi

if [[ -n "${ENV_FILE}" && -f "${ENV_FILE}" ]]; then
  set -a
  # shellcheck disable=SC1090
  source "${ENV_FILE}"
  set +a
fi

SAKURA_AI_TOKEN="${_ENV_TOKEN:-${SAKURA_AI_TOKEN:-}}"
SAKURA_AI_BASE_URL="${_ENV_BASE_URL:-${SAKURA_AI_BASE_URL:-https://api.ai.sakura.ad.jp/v1}}"
SAKURA_AI_MODEL="${_ENV_MODEL:-${SAKURA_AI_MODEL:-preview/DeepSeek-V4.1-Flash-1017}}"

if [[ -z "${SAKURA_AI_TOKEN}" ]]; then
  echo "エラー: SAKURA_AI_TOKEN が設定されていません。" >&2
  echo ".env に SAKURA_AI_TOKEN=<UUID>:<シークレット> を設定するか、環境変数で指定してください。" >&2
  exit 1
fi

BASE_URL="${SAKURA_AI_BASE_URL}"
MODEL="${SAKURA_AI_MODEL}"
PROMPT="${1:-こんにちは！}"

PAYLOAD=$(python3 - "$MODEL" "$PROMPT" <<'PY'
import json, sys
model, prompt = sys.argv[1], sys.argv[2]
print(json.dumps({
    "model": model,
    "messages": [
        {"role": "user", "content": prompt}
    ],
    "temperature": 0.7,
    "max_tokens": 2048,
    "stream": False,
}, ensure_ascii=False))
PY
)

curl --silent --show-error --fail-with-body --location "${BASE_URL%/}/chat/completions" \
  --header "Accept: application/json" \
  --header "Authorization: Bearer ${SAKURA_AI_TOKEN}" \
  --header "Content-Type: application/json" \
  --data "${PAYLOAD}"
echo
