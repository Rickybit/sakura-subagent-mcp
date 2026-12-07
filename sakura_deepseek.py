#!/usr/bin/env python3
"""さくらのAI Engine (DeepSeek-V4.1-Flash-1017) 用クライアント & CLI。

標準ライブラリのみで動作します。
参考: https://manual.sakura.ad.jp/cloud/ai-engine/02-howto.html#id10
"""

from __future__ import annotations

import argparse
import base64
import json
import mimetypes
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Iterator

DEFAULT_BASE_URL = "https://api.ai.sakura.ad.jp/v1"
DEFAULT_MODEL = "preview/DeepSeek-V4.1-Flash-1017"
DEFAULT_MAX_TOKENS = 4096


def load_dotenv(env_path: Path) -> None:
    """シンプルな .env ローダー（既存の環境変数は上書きしない）。"""
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if key and key not in os.environ:
            os.environ[key] = value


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
            raise ValueError(
                "SAKURA_AI_TOKEN が未設定です。.env に SAKURA_AI_TOKEN=<UUID>:<シークレット> を設定するか、環境変数で指定してください。"
            )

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


def run_once(
    client: SakuraAIEngineClient,
    messages: list[dict[str, Any]],
    *,
    temperature: float,
    max_tokens: int,
    stream: bool,
    show_reasoning: bool,
    raw: bool,
) -> str:
    if raw:
        data = client.chat(messages, temperature=temperature, max_tokens=max_tokens)
        print(json.dumps(data, ensure_ascii=False, indent=2))
        choices = data.get("choices") or []
        if choices:
            return (choices[0].get("message") or {}).get("content") or ""
        return ""

    if not stream:
        data = client.chat(messages, temperature=temperature, max_tokens=max_tokens)
        choices = data.get("choices") or []
        if not choices:
            print(json.dumps(data, ensure_ascii=False, indent=2))
            return ""
        choice = choices[0]
        msg = choice.get("message") or {}
        reasoning = extract_reasoning(msg)
        content = msg.get("content") or ""
        finish_reason = choice.get("finish_reason")

        if show_reasoning and reasoning:
            print(f"[Reasoning]\n{reasoning}\n[/Reasoning]\n")
        if content:
            print(content)
        if finish_reason == "length":
            print(
                "\n[警告] finish_reason=length です。思考(reasoning)と回答の合計が max_tokens に達しました。--max-tokens を増やしてください。",
                file=sys.stderr,
            )
        return content

    content_parts: list[str] = []
    in_reasoning = False
    finish_reason = None

    for chunk in client.chat_stream(messages, temperature=temperature, max_tokens=max_tokens):
        choices = chunk.get("choices") or []
        if not choices:
            continue
        choice = choices[0]
        if choice.get("finish_reason"):
            finish_reason = choice["finish_reason"]
        delta = choice.get("delta") or {}

        r_delta = extract_reasoning(delta)
        if r_delta and show_reasoning:
            if not in_reasoning:
                print("[Reasoning]\n", end="", flush=True)
                in_reasoning = True
            print(r_delta, end="", flush=True)

        c_delta = delta.get("content")
        if c_delta:
            if in_reasoning:
                print("\n[/Reasoning]\n", end="", flush=True)
                in_reasoning = False
            content_parts.append(c_delta)
            print(c_delta, end="", flush=True)

    if in_reasoning:
        print("\n[/Reasoning]", end="", flush=True)
    print()

    if finish_reason == "length":
        print(
            "[警告] finish_reason=length です。思考(reasoning)と回答の合計が max_tokens に達しました。--max-tokens を増やしてください。",
            file=sys.stderr,
        )
    return "".join(content_parts)


def run_interactive(
    client: SakuraAIEngineClient,
    *,
    system_prompt: str | None,
    temperature: float,
    max_tokens: int,
    stream: bool,
    show_reasoning: bool,
) -> None:
    messages: list[dict[str, Any]] = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})

    print(f"さくらのAI Engine 対話モード (model: {client.model})")
    print("終了するには exit / quit または Ctrl+C を入力してください。\n")

    while True:
        try:
            user_input = input("You> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n終了します。")
            break

        if not user_input:
            continue
        if user_input.lower() in {"exit", "quit", "/exit", "/quit"}:
            print("終了します。")
            break
        if user_input == "/clear":
            messages = [{"role": "system", "content": system_prompt}] if system_prompt else []
            print("会話履歴をクリアしました。\n")
            continue

        messages.append({"role": "user", "content": user_input})
        print("DeepSeek> ", end="", flush=True)
        try:
            reply = run_once(
                client,
                messages,
                temperature=temperature,
                max_tokens=max_tokens,
                stream=stream,
                show_reasoning=show_reasoning,
                raw=False,
            )
            messages.append({"role": "assistant", "content": reply})
        except Exception as e:
            print(f"\nエラー: {e}", file=sys.stderr)
            messages.pop()
        print()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="さくらのAI Engine で DeepSeek-V4.1-Flash-1017 を利用するCLI"
    )
    parser.add_argument("prompt", nargs="?", help="送信するプロンプト（省略すると対話モードで起動）")
    parser.add_argument("-m", "--model", help=f"モデルID (既定: {DEFAULT_MODEL})")
    parser.add_argument("-s", "--system", help="system プロンプト")
    parser.add_argument("-i", "--image", action="append", help="添付する画像ファイルパス（複数指定可）")
    parser.add_argument("-t", "--temperature", type=float, default=0.7, help="temperature (既定: 0.7)")
    parser.add_argument(
        "--max-tokens",
        type=int,
        default=DEFAULT_MAX_TOKENS,
        help=f"max_tokens (既定: {DEFAULT_MAX_TOKENS}。reasoningモデルでは大きめ推奨)",
    )
    parser.add_argument("--no-stream", action="store_true", help="ストリーミングを無効化する")
    parser.add_argument("--show-reasoning", action="store_true", help="思考過程 (reasoning) も表示する")
    parser.add_argument("--raw", action="store_true", help="APIレスポンスの生JSONを表示する（非ストリーミング）")
    return parser.parse_args()


def main() -> int:
    load_dotenv(Path(__file__).resolve().parent / ".env")
    args = parse_args()

    try:
        client = SakuraAIEngineClient(model=args.model)
    except ValueError as e:
        print(f"設定エラー: {e}", file=sys.stderr)
        return 1

    stream = not args.no_stream

    if args.prompt is None:
        run_interactive(
            client,
            system_prompt=args.system,
            temperature=args.temperature,
            max_tokens=args.max_tokens,
            stream=stream,
            show_reasoning=args.show_reasoning,
        )
        return 0

    messages: list[dict[str, Any]] = []
    if args.system:
        messages.append({"role": "system", "content": args.system})
    messages.append(build_user_message(args.prompt, args.image))

    try:
        run_once(
            client,
            messages,
            temperature=args.temperature,
            max_tokens=args.max_tokens,
            stream=stream,
            show_reasoning=args.show_reasoning,
            raw=args.raw,
        )
    except Exception as e:
        print(f"実行エラー: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
