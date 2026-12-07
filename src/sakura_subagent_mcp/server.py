"""さくらのAI Engine 用 Stdio MCP サーバー（`sakura-subagent-mcp` コマンド）。

外部依存なし（Python 3 標準ライブラリのみ）で動作します。
提供ツール:
  - sakura_deepseek_ask: 単発／セッション継続での質問・レビュー・生成（ファイル添付対応）
  - sakura_deepseek_subagent: ワークスペース内でツール呼び出しループを行う自律サブエージェント

ツール名は既存クライアントとの互換のため `sakura_deepseek_*` のままです（`model` 引数で GLM なども指定可）。
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import Any

from . import __version__
from .client import (
    DEFAULT_MAX_TOKENS,
    DEFAULT_MODEL,
    MAX_OUTPUT_TOKENS,
    SakuraAIEngineClient,
    extract_reasoning,
)
from .config import load_settings, missing_token_message

SERVER_NAME = "sakura-subagent-mcp"
SERVER_VERSION = __version__
DEFAULT_PROTOCOL_VERSION = "2025-03-26"

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", ".mypy_cache", ".pytest_cache"}
MAX_FILE_BYTES = 32_768

# セッションIDごとの会話履歴（MCPサーバープロセス内で保持）
SESSIONS: dict[str, list[dict[str, Any]]] = {}

# 1セッションで保持する往復（user+assistant）の上限。古いものから捨てる。
MAX_SESSION_TURNS = 20


def trim_session(
    messages: list[dict[str, Any]], max_turns: int = MAX_SESSION_TURNS
) -> list[dict[str, Any]]:
    """セッション履歴を直近 max_turns 往復までに切り詰めた新しいリストを返す。

    先頭の system メッセージは保持し、それ以外は末尾の max_turns * 2 件のみ残す。
    入力リストは変更しない。
    """
    if not messages:
        return []

    head: list[dict[str, Any]] = []
    rest: list[dict[str, Any]] = list(messages)
    if rest and rest[0].get("role") == "system":
        head = [rest[0]]
        rest = rest[1:]

    limit = max(0, int(max_turns)) * 2
    if limit == 0:
        return head
    return head + rest[-limit:]


def log(msg: str) -> None:
    print(f"[{SERVER_NAME}] {msg}", file=sys.stderr, flush=True)


def create_client(model_override: str | None = None) -> SakuraAIEngineClient:
    """毎回 .env を再読み込みしてクライアントを生成する（トークン更新に再起動不要）。"""
    settings = load_settings(model_override)
    if not settings.token:
        raise ValueError(missing_token_message())
    return SakuraAIEngineClient(token=settings.token, base_url=settings.base_url, model=settings.model)


def is_secret_env_file(path: Path) -> bool:
    name = path.name.lower()
    if name in {".env.example", ".env.sample", ".env.template"}:
        return False
    return name == ".env" or name.startswith(".env.")


def resolve_safe_path(root: Path, rel_or_abs: str) -> Path:
    root_resolved = root.resolve()
    candidate = Path(rel_or_abs)
    if not candidate.is_absolute():
        candidate = root_resolved / candidate
    resolved = candidate.resolve()
    if not resolved.is_relative_to(root_resolved):
        raise ValueError(f"ワークスペース外へのアクセスは禁止されています: {rel_or_abs}")
    if ".git" in resolved.relative_to(root_resolved).parts:
        raise ValueError(f".git ディレクトリへのアクセスは禁止されています: {rel_or_abs}")
    if is_secret_env_file(resolved):
        raise ValueError(f"シークレット保護のため {resolved.name} にはアクセスできません。")
    return resolved


def tool_list_files(root: Path, path: str = ".", max_entries: int = 200) -> str:
    target = resolve_safe_path(root, path)
    if not target.exists():
        return f"エラー: パスが存在しません: {path}"
    if target.is_file():
        return str(target.relative_to(root.resolve()))

    root_resolved = root.resolve()
    entries: list[str] = []
    limit = max(1, min(int(max_entries), 500))
    truncated = False

    for dirpath, dirnames, filenames in os.walk(target):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        rel_dir = Path(dirpath).resolve().relative_to(root_resolved)
        for fname in sorted(filenames):
            fpath = Path(dirpath) / fname
            if is_secret_env_file(fpath):
                continue
            rel = (rel_dir / fname) if str(rel_dir) != "." else Path(fname)
            entries.append(str(rel))
            if len(entries) >= limit:
                truncated = True
                break
        if truncated:
            break

    if not entries:
        return "(ファイルなし)"
    out = "\n".join(entries)
    if truncated:
        out += f"\n... (上限 {limit} 件で省略)"
    return out


def tool_read_file(root: Path, path: str, start_line: int = 1, end_line: int = 300) -> str:
    target = resolve_safe_path(root, path)
    if not target.is_file():
        return f"エラー: ファイルが見つかりません: {path}"
    data = target.read_bytes()
    if b"\x00" in data[:1024]:
        return f"エラー: バイナリファイルは読み取れません: {path}"
    text = data.decode("utf-8", errors="replace")
    lines = text.splitlines()
    total = len(lines)
    start = max(1, int(start_line))
    end = min(total, max(start, int(end_line)))
    selected = [f"{i}: {lines[i - 1]}" for i in range(start, end + 1)]
    body = "\n".join(selected)
    if len(body.encode("utf-8")) > MAX_FILE_BYTES:
        body = body.encode("utf-8")[:MAX_FILE_BYTES].decode("utf-8", errors="ignore") + "\n... (サイズ上限により省略)"
    return f"[{path} L{start}-{end} / 全{total}行]\n{body}"


def tool_search_text(root: Path, pattern: str, path: str = ".", max_matches: int = 50) -> str:
    target = resolve_safe_path(root, path)
    if not target.exists():
        return f"エラー: パスが存在しません: {path}"
    try:
        regex = re.compile(pattern)
    except re.error:
        regex = re.compile(re.escape(pattern))

    root_resolved = root.resolve()
    limit = max(1, min(int(max_matches), 200))
    matches: list[str] = []

    files_to_scan: list[Path] = []
    if target.is_file():
        files_to_scan = [target]
    else:
        for dirpath, dirnames, filenames in os.walk(target):
            dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
            for fname in sorted(filenames):
                fpath = Path(dirpath) / fname
                if not is_secret_env_file(fpath):
                    files_to_scan.append(fpath)

    for fpath in files_to_scan:
        try:
            # シンボリックリンクはリンク先で判定する（ワークスペース外・.git・.env を指すものは飛ばす）
            try:
                fpath = resolve_safe_path(root, str(fpath))
            except ValueError:
                continue
            if fpath.stat().st_size > 1_000_000:
                continue
            raw = fpath.read_bytes()
            if b"\x00" in raw[:1024]:
                continue
            rel = fpath.relative_to(root_resolved)
            for idx, line in enumerate(raw.decode("utf-8", errors="replace").splitlines(), start=1):
                if regex.search(line):
                    matches.append(f"{rel}:{idx}: {line[:240]}")
                    if len(matches) >= limit:
                        matches.append(f"... (上限 {limit} 件で省略)")
                        return "\n".join(matches)
        except OSError:
            continue

    return "\n".join(matches) if matches else "(一致なし)"


def tool_write_file(root: Path, path: str, content: str, modified: set[str]) -> str:
    target = resolve_safe_path(root, path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    rel = str(target.relative_to(root.resolve()))
    modified.add(rel)
    return f"書き込み完了: {rel} ({len(content)} 文字)"


def tool_edit_file(root: Path, path: str, old_text: str, new_text: str, modified: set[str]) -> str:
    target = resolve_safe_path(root, path)
    if not target.is_file():
        return f"エラー: ファイルが見つかりません: {path}"
    original = target.read_text(encoding="utf-8")
    count = original.count(old_text)
    if count == 0:
        return f"エラー: 指定された old_text が見つかりません ({path})"
    if count > 1:
        return f"エラー: old_text が {count} 箇所に一致しました。前後を含めて一意にしてください ({path})"
    updated = original.replace(old_text, new_text, 1)
    target.write_text(updated, encoding="utf-8")
    rel = str(target.relative_to(root.resolve()))
    modified.add(rel)
    return f"編集完了: {rel}"


def build_subagent_tool_schemas(mode: str) -> list[dict[str, Any]]:
    tools: list[dict[str, Any]] = [
        {
            "type": "function",
            "function": {
                "name": "list_files",
                "description": "List files within the workspace directory.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string", "description": "Relative directory path (default '.')"},
                        "max_entries": {"type": "integer", "description": "Max files to return (default 200)"},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "read_file",
                "description": "Read a line range from a UTF-8 text file within the workspace.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string", "description": "Relative file path"},
                        "start_line": {"type": "integer", "description": "1-based start line (default 1)"},
                        "end_line": {"type": "integer", "description": "1-based end line (default 300)"},
                    },
                    "required": ["path"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "search_text",
                "description": "Search for a regex or text pattern across files in the workspace.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "pattern": {"type": "string", "description": "Regex or literal pattern"},
                        "path": {"type": "string", "description": "Relative directory or file path (default '.')"},
                        "max_matches": {"type": "integer", "description": "Max matching lines (default 50)"},
                    },
                    "required": ["pattern"],
                },
            },
        },
    ]

    if mode == "edit":
        tools.extend(
            [
                {
                    "type": "function",
                    "function": {
                        "name": "write_file",
                        "description": "Create or overwrite a UTF-8 file inside the workspace.",
                        "parameters": {
                            "type": "object",
                            "properties": {
                                "path": {"type": "string", "description": "Relative file path"},
                                "content": {"type": "string", "description": "Full file contents"},
                            },
                            "required": ["path", "content"],
                        },
                    },
                },
                {
                    "type": "function",
                    "function": {
                        "name": "edit_file",
                        "description": "Replace a unique exact substring inside a file in the workspace.",
                        "parameters": {
                            "type": "object",
                            "properties": {
                                "path": {"type": "string", "description": "Relative file path"},
                                "old_text": {"type": "string", "description": "Exact existing text to replace"},
                                "new_text": {"type": "string", "description": "Replacement text"},
                            },
                            "required": ["path", "old_text", "new_text"],
                        },
                    },
                },
            ]
        )
    return tools


def handle_sakura_deepseek_ask(args: dict[str, Any]) -> str:
    prompt = str(args.get("prompt") or "").strip()
    if not prompt:
        raise ValueError("prompt は必須です。")

    system_prompt = args.get("system")
    files = args.get("files") or []
    session_id = args.get("session_id")
    reset_session = bool(args.get("reset_session", False))
    model_override = args.get("model")
    temperature = float(args.get("temperature", 0.7))
    max_tokens = int(args.get("max_tokens", DEFAULT_MAX_TOKENS))
    include_reasoning = bool(args.get("include_reasoning", False))

    client = create_client(model_override)

    # 添付ファイルの読み込み
    attached_blocks: list[str] = []
    for raw_path in files:
        fpath = Path(str(raw_path)).expanduser().resolve()
        if is_secret_env_file(fpath):
            raise ValueError(f"シークレット保護のため {fpath.name} は添付できません。")
        if not fpath.is_file():
            raise ValueError(f"添付ファイルが見つかりません: {raw_path}")
        raw = fpath.read_bytes()
        if b"\x00" in raw[:1024]:
            raise ValueError(f"バイナリファイルは添付できません: {raw_path}")
        text = raw.decode("utf-8", errors="replace")
        if len(raw) > MAX_FILE_BYTES:
            text = raw[:MAX_FILE_BYTES].decode("utf-8", errors="ignore") + "\n... (サイズ上限により省略)"
        attached_blocks.append(f"--- File: {raw_path} ---\n{text}\n--- End File ---")

    user_content = prompt
    if attached_blocks:
        user_content = "\n\n".join(attached_blocks) + "\n\n" + prompt

    if session_id:
        sid = str(session_id)
        if reset_session or sid not in SESSIONS:
            SESSIONS[sid] = []
            if system_prompt:
                SESSIONS[sid].append({"role": "system", "content": str(system_prompt)})
        messages = list(SESSIONS[sid])
        messages.append({"role": "user", "content": user_content})
    else:
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": str(system_prompt)})
        messages.append({"role": "user", "content": user_content})

    resp = client.chat(messages, temperature=temperature, max_tokens=max_tokens)
    choices = resp.get("choices") or []
    if not choices:
        return json.dumps(resp, ensure_ascii=False, indent=2)

    choice = choices[0]
    msg = choice.get("message") or {}
    content = msg.get("content") or ""
    reasoning = extract_reasoning(msg)
    finish_reason = choice.get("finish_reason")

    if session_id:
        SESSIONS[str(session_id)] = trim_session(
            messages + [{"role": "assistant", "content": content}]
        )

    parts: list[str] = []
    if include_reasoning and reasoning:
        parts.append(f"[Reasoning]\n{reasoning}\n[/Reasoning]")
    parts.append(content if content else "(content が空でした)")
    if finish_reason == "length":
        parts.append(
            "[警告] finish_reason=length です。reasoning と回答が max_tokens に達しました。max_tokens を増やしてください。"
        )
    return "\n\n".join(parts)


def handle_sakura_deepseek_subagent(args: dict[str, Any]) -> str:
    task = str(args.get("task") or "").strip()
    cwd_str = str(args.get("cwd") or "").strip()
    if not task:
        raise ValueError("task は必須です。")
    if not cwd_str:
        raise ValueError("cwd は必須です。")

    root = Path(cwd_str).expanduser().resolve()
    if not root.is_dir():
        raise ValueError(f"cwd がディレクトリとして存在しません: {cwd_str}")

    mode = str(args.get("mode") or "readonly")
    if mode not in {"readonly", "edit"}:
        raise ValueError("mode は 'readonly' または 'edit' を指定してください。")

    extra_system = str(args.get("system") or "").strip()
    model_override = args.get("model")
    max_steps = max(1, min(int(args.get("max_steps", 12)), 25))
    max_tokens = int(args.get("max_tokens", DEFAULT_MAX_TOKENS))
    temperature = float(args.get("temperature", 0.3))
    include_reasoning = bool(args.get("include_reasoning", False))

    client = create_client(model_override)
    tools = build_subagent_tool_schemas(mode)

    system_lines = [
        "You are an autonomous subagent delegated a task by a parent coding agent.",
        f"Workspace root: {root}",
        f"Mode: {mode} ({'read-only investigation' if mode == 'readonly' else 'read and file editing enabled'}).",
        "Use the provided workspace tools to inspect files before drawing conclusions.",
        f"You have at most {max_steps} tool-calling steps; be efficient and stop calling tools once you have enough information to answer accurately.",
        "When finished, return a clear, concise report with concrete file paths and findings (or edits made).",
    ]
    if extra_system:
        system_lines.append(extra_system)

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": "\n".join(system_lines)},
        {"role": "user", "content": task},
    ]

    tool_trace: list[str] = []
    modified_files: set[str] = set()
    final_content = ""
    final_reasoning: str | None = None
    last_finish_reason: str | None = None
    steps_used = 0

    for step in range(1, max_steps + 1):
        steps_used = step
        resp = client.chat(
            messages,
            temperature=temperature,
            max_tokens=max_tokens,
            tools=tools,
            tool_choice="auto",
        )
        choices = resp.get("choices") or []
        if not choices:
            final_content = json.dumps(resp, ensure_ascii=False, indent=2)
            break

        choice = choices[0]
        last_finish_reason = choice.get("finish_reason")
        msg = choice.get("message") or {}
        content = msg.get("content") or ""
        reasoning = extract_reasoning(msg)
        tool_calls = msg.get("tool_calls") or []

        if not tool_calls:
            final_content = content
            final_reasoning = reasoning
            break

        assistant_msg: dict[str, Any] = {
            "role": "assistant",
            "content": content,
            "tool_calls": tool_calls,
        }
        messages.append(assistant_msg)

        for tc in tool_calls:
            tc_id = tc.get("id") or f"call_{step}"
            fn = tc.get("function") or {}
            fn_name = str(fn.get("name") or "")
            raw_fn_args = fn.get("arguments") or "{}"
            try:
                fn_args = json.loads(raw_fn_args) if isinstance(raw_fn_args, str) else dict(raw_fn_args)
            except Exception as e:
                fn_args = {}
                tool_result = f"エラー: 引数JSONのパースに失敗しました: {e}"
            else:
                try:
                    if fn_name == "list_files":
                        tool_result = tool_list_files(
                            root,
                            path=str(fn_args.get("path", ".")),
                            max_entries=int(fn_args.get("max_entries", 200)),
                        )
                    elif fn_name == "read_file":
                        tool_result = tool_read_file(
                            root,
                            path=str(fn_args["path"]),
                            start_line=int(fn_args.get("start_line", 1)),
                            end_line=int(fn_args.get("end_line", 300)),
                        )
                    elif fn_name == "search_text":
                        tool_result = tool_search_text(
                            root,
                            pattern=str(fn_args["pattern"]),
                            path=str(fn_args.get("path", ".")),
                            max_matches=int(fn_args.get("max_matches", 50)),
                        )
                    elif fn_name == "write_file" and mode == "edit":
                        tool_result = tool_write_file(
                            root,
                            path=str(fn_args["path"]),
                            content=str(fn_args["content"]),
                            modified=modified_files,
                        )
                    elif fn_name == "edit_file" and mode == "edit":
                        tool_result = tool_edit_file(
                            root,
                            path=str(fn_args["path"]),
                            old_text=str(fn_args["old_text"]),
                            new_text=str(fn_args["new_text"]),
                            modified=modified_files,
                        )
                    else:
                        tool_result = f"エラー: 未対応または権限外のツールです: {fn_name}"
                except Exception as e:
                    tool_result = f"エラー: {e}"

            arg_preview = json.dumps(fn_args, ensure_ascii=False)
            if len(arg_preview) > 120:
                arg_preview = arg_preview[:117] + "..."
            tool_trace.append(f"- step {step}: `{fn_name}({arg_preview})`")

            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc_id,
                    "content": tool_result,
                }
            )
    else:
        # ステップ上限に達した場合はツールを無効化して最終回答を1回だけ生成させる
        messages.append(
            {
                "role": "user",
                "content": "ツール実行の最大ステップ数に達しました。これまでの調査結果をもとに最終回答を簡潔にまとめてください。",
            }
        )
        wrap_resp = client.chat(
            messages,
            temperature=temperature,
            max_tokens=max_tokens,
            tools=None,
        )
        wrap_choices = wrap_resp.get("choices") or []
        if wrap_choices:
            wrap_choice = wrap_choices[0]
            last_finish_reason = wrap_choice.get("finish_reason")
            wrap_msg = wrap_choice.get("message") or {}
            final_content = wrap_msg.get("content") or ""
            final_reasoning = extract_reasoning(wrap_msg)
        final_content = (
            final_content
            or f"最大ステップ数 ({max_steps}) に達しました。必要に応じて max_steps を増やして再実行してください。"
        )

    parts: list[str] = []
    if include_reasoning and final_reasoning:
        parts.append(f"[Reasoning]\n{final_reasoning}\n[/Reasoning]")
    parts.append(final_content if final_content else "(最終回答が空でした)")

    meta_lines = [
        "---",
        f"model: `{client.model}` | mode: `{mode}` | steps: `{steps_used}/{max_steps}`",
    ]
    if modified_files:
        meta_lines.append("modified_files: " + ", ".join(sorted(modified_files)))
    if tool_trace:
        meta_lines.append("tool_calls:\n" + "\n".join(tool_trace))
    if last_finish_reason == "length":
        meta_lines.append(
            "[警告] finish_reason=length です。max_tokens を増やすと完全な回答が得られる場合があります。"
        )
    parts.append("\n".join(meta_lines))
    return "\n\n".join(parts)


MCP_TOOLS: list[dict[str, Any]] = [
    {
        "name": "sakura_deepseek_ask",
        "description": (
            f"Ask or delegate a task to a model on Sakura AI Engine (default: {DEFAULT_MODEL}; "
            "pass `model`, e.g. preview/GLM-5.3-Flash, to switch). "
            "Supports code review, second opinions, drafting, multi-turn sessions via session_id "
            f"(last {MAX_SESSION_TURNS} turns kept), and attaching local file contents via files."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {
                    "type": "string",
                    "description": "Prompt or instruction to send to the model.",
                },
                "system": {
                    "type": "string",
                    "description": "Optional system prompt.",
                },
                "files": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional list of local file paths whose text contents will be attached as context.",
                },
                "session_id": {
                    "type": "string",
                    "description": "Optional session ID to maintain multi-turn conversation history.",
                },
                "reset_session": {
                    "type": "boolean",
                    "description": "If true, clears existing history for session_id before sending.",
                },
                "model": {
                    "type": "string",
                    "description": f"Optional model ID override (default: {DEFAULT_MODEL}).",
                },
                "temperature": {
                    "type": "number",
                    "description": "Sampling temperature (default: 0.7).",
                },
                "max_tokens": {
                    "type": "integer",
                    "description": f"Maximum tokens including reasoning (default: {DEFAULT_MAX_TOKENS}, max: {MAX_OUTPUT_TOKENS}).",
                },
                "include_reasoning": {
                    "type": "boolean",
                    "description": "If true, include the model's reasoning field in the response.",
                },
            },
            "required": ["prompt"],
        },
    },
    {
        "name": "sakura_deepseek_subagent",
        "description": (
            f"Run a Sakura AI Engine model (default: {DEFAULT_MODEL}; switch with `model`) "
            "as an autonomous tool-calling subagent "
            "confined to a workspace directory (cwd). In 'readonly' mode (default), it can list, read, "
            "and search files to investigate and report back. In 'edit' mode, it can also write and edit files inside cwd."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "task": {
                    "type": "string",
                    "description": "Clear task description and expected output for the subagent.",
                },
                "cwd": {
                    "type": "string",
                    "description": "Absolute path to the workspace root directory the subagent may access.",
                },
                "mode": {
                    "type": "string",
                    "enum": ["readonly", "edit"],
                    "description": "Tool permissions: 'readonly' (default) or 'edit'.",
                },
                "system": {
                    "type": "string",
                    "description": "Optional extra system instructions.",
                },
                "model": {
                    "type": "string",
                    "description": f"Optional model ID override (default: {DEFAULT_MODEL}).",
                },
                "max_steps": {
                    "type": "integer",
                    "description": "Maximum tool-calling steps (default: 12, max: 25).",
                },
                "max_tokens": {
                    "type": "integer",
                    "description": f"Maximum tokens per LLM turn including reasoning (default: {DEFAULT_MAX_TOKENS}, max: {MAX_OUTPUT_TOKENS}).",
                },
                "temperature": {
                    "type": "number",
                    "description": "Sampling temperature (default: 0.3).",
                },
                "include_reasoning": {
                    "type": "boolean",
                    "description": "If true, include the final turn's reasoning trace.",
                },
            },
            "required": ["task", "cwd"],
        },
    },
]


def send_jsonrpc(message: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(message, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def handle_request(req: dict[str, Any]) -> None:
    method = req.get("method")
    req_id = req.get("id")
    params = req.get("params") or {}

    # Notification（id なし）にはレスポンスを返さない
    if req_id is None:
        return

    if method == "initialize":
        client_ver = params.get("protocolVersion")
        protocol_version = client_ver if isinstance(client_ver, str) and client_ver else DEFAULT_PROTOCOL_VERSION
        send_jsonrpc(
            {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": protocol_version,
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
                },
            }
        )
        return

    if method == "ping":
        send_jsonrpc({"jsonrpc": "2.0", "id": req_id, "result": {}})
        return

    if method == "tools/list":
        send_jsonrpc({"jsonrpc": "2.0", "id": req_id, "result": {"tools": MCP_TOOLS}})
        return

    if method == "tools/call":
        tool_name = params.get("name")
        tool_args = params.get("arguments") or {}
        try:
            if tool_name == "sakura_deepseek_ask":
                result_text = handle_sakura_deepseek_ask(tool_args)
            elif tool_name == "sakura_deepseek_subagent":
                result_text = handle_sakura_deepseek_subagent(tool_args)
            else:
                send_jsonrpc(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "error": {"code": -32602, "message": f"Unknown tool: {tool_name}"},
                    }
                )
                return

            send_jsonrpc(
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": result_text}],
                        "isError": False,
                    },
                }
            )
        except Exception as e:
            send_jsonrpc(
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": f"エラー: {e}"}],
                        "isError": True,
                    },
                }
            )
        return

    send_jsonrpc(
        {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }
    )


def main() -> int:
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError as e:
            send_jsonrpc(
                {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32700, "message": f"Parse error: {e}"},
                }
            )
            continue
        if isinstance(req, dict):
            handle_request(req)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
