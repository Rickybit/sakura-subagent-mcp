"""さくらのAI Engine 用 CLI（`sakura-subagent` コマンド）。"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from . import __version__
from .client import (
    DEFAULT_MAX_TOKENS,
    DEFAULT_MODEL,
    MAX_OUTPUT_TOKENS,
    SakuraAIEngineClient,
    build_user_message,
    extract_reasoning,
)
from .config import load_settings, missing_token_message


EMPTY_CONTENT_WARNING = (
    "[警告] 回答 (content) が空でした。モデルが思考だけで終わることがあります。"
    "もう一度実行するか、--show-reasoning で思考過程を確認してください。"
)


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
        elif not content:
            print(EMPTY_CONTENT_WARNING, file=sys.stderr)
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
    elif not content_parts:
        print(EMPTY_CONTENT_WARNING, file=sys.stderr)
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
        print("AI> ", end="", flush=True)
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
        prog="sakura-subagent",
        description="さくらのAI Engine のモデル（既定: DeepSeek-V4.1-Flash-1017）を利用するCLI",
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
        help=f"max_tokens (既定: {DEFAULT_MAX_TOKENS}、上限: {MAX_OUTPUT_TOKENS}。reasoning も含む)",
    )
    parser.add_argument("--no-stream", action="store_true", help="ストリーミングを無効化する")
    parser.add_argument("--show-reasoning", action="store_true", help="思考過程 (reasoning) も表示する")
    parser.add_argument("--raw", action="store_true", help="APIレスポンスの生JSONを表示する（非ストリーミング）")
    parser.add_argument("-V", "--version", action="version", version=f"%(prog)s {__version__}")
    return parser.parse_args()


def main() -> int:
    args = parse_args()

    settings = load_settings(args.model)
    if not settings.token:
        print(f"設定エラー: {missing_token_message()}", file=sys.stderr)
        return 1
    client = SakuraAIEngineClient(token=settings.token, base_url=settings.base_url, model=settings.model)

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
