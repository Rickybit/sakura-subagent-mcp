"""さくらのAI Engine（OpenAI 互換 Chat Completions API）用クライアント。

標準ライブラリのみで動作します。
参考: https://manual.sakura.ad.jp/cloud/ai-engine/02-howto.html#id10
"""

from __future__ import annotations

import base64
import json
import mimetypes
import os
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Iterator

from .config import DEFAULT_BASE_URL, DEFAULT_MODEL, missing_token_message

DEFAULT_MAX_TOKENS = 4096


def encode_image_data_url(image_path: Path) -> str:
    if not image_path.is_file():
        raise FileNotFoundError(f"画像ファイルが見つかりません: {image_path}")
    mime_type, _ = mimetypes.guess_type(str(image_path))
    if not mime_type:
        mime_type = "image/png"
    b64 = base64.b64encode(image_path.read_bytes()).decode("ascii")
    return f"data:{mime_type};base64,{b64}"


def build_user_message(text: str, image_paths: list[str] | None = None) -> dict[str, Any]:
    if not image_paths:
        return {"role": "user", "content": text}
    content: list[dict[str, Any]] = [{"type": "text", "text": text}]
    for img in image_paths:
        data_url = encode_image_data_url(Path(img))
        content.append({"type": "image_url", "image_url": {"url": data_url}})
    return {"role": "user", "content": content}


class SakuraAIEngineClient:
    def __init__(
        self,
        token: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        timeout: int = 180,
    ) -> None:
        self.token = (token or os.environ.get("SAKURA_AI_TOKEN", "")).strip()
        self.base_url = (base_url or os.environ.get("SAKURA_AI_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
        self.model = (model or os.environ.get("SAKURA_AI_MODEL") or DEFAULT_MODEL).strip()
        self.timeout = timeout

        if not self.token:
            raise ValueError(missing_token_message())

    def _build_request(self, payload: dict[str, Any], stream: bool) -> urllib.request.Request:
        url = f"{self.base_url}/chat/completions"
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {
            "Accept": "text/event-stream" if stream else "application/json",
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
        }
        return urllib.request.Request(url, data=body, headers=headers, method="POST")

    def chat(
        self,
        messages: list[dict[str, Any]],
        *,
        model: str | None = None,
        temperature: float = 0.7,
        max_tokens: int = DEFAULT_MAX_TOKENS,
        tools: list[dict[str, Any]] | None = None,
        tool_choice: str | dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": model or self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": False,
        }
        if tools:
            payload["tools"] = tools
            if tool_choice is not None:
                payload["tool_choice"] = tool_choice
        req = self._build_request(payload, stream=False)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"HTTP {e.code} エラー: {err_body}") from e
        except urllib.error.URLError as e:
            raise RuntimeError(f"接続エラー: {e.reason}") from e

    def chat_stream(
        self,
        messages: list[dict[str, Any]],
        *,
        model: str | None = None,
        temperature: float = 0.7,
        max_tokens: int = DEFAULT_MAX_TOKENS,
    ) -> Iterator[dict[str, Any]]:
        payload = {
            "model": model or self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
        }
        req = self._build_request(payload, stream=True)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                for raw_line in resp:
                    line = raw_line.decode("utf-8", errors="replace").strip()
                    if not line or not line.startswith("data:"):
                        continue
                    data_str = line[len("data:") :].strip()
                    if data_str == "[DONE]":
                        break
                    yield json.loads(data_str)
        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"HTTP {e.code} エラー: {err_body}") from e
        except urllib.error.URLError as e:
            raise RuntimeError(f"接続エラー: {e.reason}") from e


def extract_reasoning(obj: dict[str, Any]) -> str | None:
    return obj.get("reasoning") or obj.get("reasoning_content")
