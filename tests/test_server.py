"""server.py のテスト（ネットワークは一切使わない）。

handle_request の出力は sys.stdout を io.StringIO に差し替えて検証する。
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sakura_subagent_mcp import server

_ENV_KEYS = (
    "SAKURA_AI_TOKEN",
    "SAKURA_AI_BASE_URL",
    "SAKURA_AI_MODEL",
    "SAKURA_ENV_FILE",
    "XDG_CONFIG_HOME",
)


@contextlib.contextmanager
def clean_env(**overrides: str):
    """SAKURA_* 系の環境変数を取り除いた状態を作る。"""
    with mock.patch.dict(os.environ, overrides, clear=False):
        for key in _ENV_KEYS:
            os.environ.pop(key, None)
        os.environ.update(overrides)
        yield


def call_handle_request(req: dict) -> list[dict]:
    """handle_request を実行し、stdout に書かれた JSON-RPC メッセージを返す。"""
    buf = io.StringIO()
    with mock.patch("sys.stdout", new=buf):
        server.handle_request(req)
    out = buf.getvalue()
    return [json.loads(line) for line in out.splitlines() if line.strip()]


class TrimSessionTests(unittest.TestCase):
    """trim_session の切り詰めロジック。"""

    def test_keeps_system_and_last_turns(self) -> None:
        """先頭 system は保持し、それ以外は末尾 max_turns*2 件のみ残す。"""
        system = {"role": "system", "content": "sys"}
        rest = []
        for i in range(5):
            rest.append({"role": "user", "content": f"u{i}"})
            rest.append({"role": "assistant", "content": f"a{i}"})
        messages = [system] + rest

        trimmed = server.trim_session(messages, max_turns=2)

        self.assertEqual(trimmed[0], system)
        self.assertEqual(trimmed[1:], rest[-4:])
        self.assertEqual(len(trimmed), 5)

    def test_does_not_mutate_input(self) -> None:
        """入力リストは変更されない。"""
        messages = [{"role": "user", "content": f"m{i}"} for i in range(10)]
        snapshot = [dict(m) for m in messages]

        server.trim_session(messages, max_turns=1)

        self.assertEqual(messages, snapshot)

    def test_without_system_message(self) -> None:
        """system メッセージが無くても動作する。"""
        messages = [{"role": "user", "content": f"m{i}"} for i in range(6)]

        trimmed = server.trim_session(messages, max_turns=2)

        self.assertEqual(trimmed, messages[-4:])

    def test_empty_list(self) -> None:
        """空リストは空リストを返す。"""
        self.assertEqual(server.trim_session([]), [])


class ResolveSafePathTests(unittest.TestCase):
    """resolve_safe_path のサンドボックス検証。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmpdir = Path(self._tmp.name)
        self.root = self.tmpdir / "root"
        self.root.mkdir()

    def test_parent_escape_is_rejected(self) -> None:
        """'../outside.txt' は拒否される。"""
        with self.assertRaises(ValueError):
            server.resolve_safe_path(self.root, "../outside.txt")

    def test_absolute_path_outside_root_is_rejected(self) -> None:
        """root 外の絶対パスは拒否される。"""
        outside = self.tmpdir / "outside.txt"
        outside.write_text("x", encoding="utf-8")
        with self.assertRaises(ValueError):
            server.resolve_safe_path(self.root, str(outside))

    def test_git_directory_is_rejected(self) -> None:
        """.git 配下は拒否される。"""
        with self.assertRaises(ValueError):
            server.resolve_safe_path(self.root, ".git/config")

    def test_secret_env_files_are_rejected(self) -> None:
        """.env と .env.local は拒否される。"""
        for name in (".env", ".env.local"):
            with self.subTest(name=name):
                with self.assertRaises(ValueError):
                    server.resolve_safe_path(self.root, name)

    def test_env_example_and_normal_file_are_allowed(self) -> None:
        """.env.example と通常のファイルは許可される。"""
        self.assertEqual(
            server.resolve_safe_path(self.root, ".env.example"),
            (self.root / ".env.example").resolve(),
        )
        self.assertEqual(
            server.resolve_safe_path(self.root, "src/a.py"),
            (self.root / "src" / "a.py").resolve(),
        )


class ToolListFilesTests(unittest.TestCase):
    """tool_list_files のシークレット除外と .git スキップ。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        (self.root / ".env").write_text("SAKURA_AI_TOKEN=secret\n", encoding="utf-8")
        (self.root / ".env.example").write_text("SAKURA_AI_TOKEN=\n", encoding="utf-8")
        (self.root / "a.py").write_text("print('hi')\n", encoding="utf-8")
        git_dir = self.root / ".git"
        git_dir.mkdir()
        (git_dir / "config").write_text("[core]\n", encoding="utf-8")

    def test_hides_env_and_git_contents(self) -> None:
        """.env は隠し、.env.example と通常ファイルは列挙し、.git は辿らない。"""
        out = server.tool_list_files(self.root)
        lines = out.splitlines()

        self.assertIn(".env.example", lines)
        self.assertIn("a.py", lines)
        self.assertNotIn(".env", lines)
        self.assertNotIn(".git/config", lines)
        self.assertNotIn("config", lines)


class ToolEditFileTests(unittest.TestCase):
    """tool_edit_file の置換とエラー処理。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.target = self.root / "a.py"
        self.target.write_text("alpha\nbeta\ngamma\n", encoding="utf-8")
        self.modified: set[str] = set()

    def test_replaces_unique_substring(self) -> None:
        """一意な部分文字列は置換される。"""
        result = server.tool_edit_file(
            self.root, "a.py", "beta", "BETA", self.modified
        )

        self.assertTrue(result.startswith("編集完了"))
        self.assertEqual(self.target.read_text(encoding="utf-8"), "alpha\nBETA\ngamma\n")
        self.assertIn("a.py", self.modified)

    def test_missing_old_text_returns_error(self) -> None:
        """old_text が見つからない場合はエラー文字列を返す。"""
        result = server.tool_edit_file(
            self.root, "a.py", "not-there", "x", self.modified
        )

        self.assertTrue(result.startswith("エラー"))
        self.assertEqual(self.target.read_text(encoding="utf-8"), "alpha\nbeta\ngamma\n")
        self.assertEqual(self.modified, set())

    def test_ambiguous_old_text_returns_error(self) -> None:
        """old_text が複数箇所に一致する場合はエラー文字列を返す。"""
        self.target.write_text("dup\ndup\n", encoding="utf-8")

        result = server.tool_edit_file(self.root, "a.py", "dup", "x", self.modified)

        self.assertTrue(result.startswith("エラー"))
        self.assertEqual(self.target.read_text(encoding="utf-8"), "dup\ndup\n")
        self.assertEqual(self.modified, set())


class SymlinkTests(unittest.TestCase):
    """シンボリックリンク経由で .env やワークスペース外を読めないこと。"""

    def setUp(self) -> None:
        self._ws = tempfile.TemporaryDirectory()
        self._out = tempfile.TemporaryDirectory()
        self.root = Path(self._ws.name)
        (self.root / ".env").write_text("SAKURA_AI_TOKEN=TOPSECRET\n", encoding="utf-8")
        (self.root / "ok.txt").write_text("TOPSECRET_IS_A_WORD_HERE\n", encoding="utf-8")
        outside = Path(self._out.name) / "private.txt"
        outside.write_text("OUTSIDE_SECRET\n", encoding="utf-8")
        os.symlink(self.root / ".env", self.root / "notes.txt")
        os.symlink(outside, self.root / "link_out.txt")

    def tearDown(self) -> None:
        self._ws.cleanup()
        self._out.cleanup()

    def test_read_through_symlink_is_blocked(self) -> None:
        for name in ("notes.txt", "link_out.txt"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                server.tool_read_file(self.root, name)

    def test_search_skips_symlinks_to_secrets_and_outside(self) -> None:
        result = server.tool_search_text(self.root, "SECRET")
        self.assertIn("ok.txt", result)
        self.assertNotIn("SAKURA_AI_TOKEN", result)
        self.assertNotIn("OUTSIDE_SECRET", result)


class HandleRequestTests(unittest.TestCase):
    """handle_request の JSON-RPC 応答。"""

    def test_initialize(self) -> None:
        """initialize はサーバー名とクライアントの protocolVersion を返す。"""
        messages = call_handle_request(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "2024-11-05"},
            }
        )

        self.assertEqual(len(messages), 1)
        result = messages[0]["result"]
        self.assertEqual(result["serverInfo"]["name"], "sakura-subagent-mcp")
        self.assertEqual(result["protocolVersion"], "2024-11-05")

    def test_tools_list(self) -> None:
        """tools/list は 2 つのツール名を返す。"""
        messages = call_handle_request(
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}
        )

        self.assertEqual(len(messages), 1)
        names = [tool["name"] for tool in messages[0]["result"]["tools"]]
        self.assertEqual(names, ["sakura_deepseek_ask", "sakura_deepseek_subagent"])

    def test_notification_produces_no_output(self) -> None:
        """id の無い通知には応答しない。"""
        messages = call_handle_request(
            {"jsonrpc": "2.0", "method": "notifications/initialized"}
        )

        self.assertEqual(messages, [])

    def test_unknown_method_returns_method_not_found(self) -> None:
        """未知のメソッドは -32601 を返す。"""
        messages = call_handle_request(
            {"jsonrpc": "2.0", "id": 3, "method": "no/such/method"}
        )

        self.assertEqual(len(messages), 1)
        self.assertEqual(messages[0]["error"]["code"], -32601)

    def test_tools_call_without_token_reports_error(self) -> None:
        """トークンが無い環境では isError=True で SAKURA_AI_TOKEN に言及する。"""
        orig_cwd = os.getcwd()
        with tempfile.TemporaryDirectory() as cwd_td, tempfile.TemporaryDirectory() as xdg_td:
            os.chdir(cwd_td)
            try:
                with clean_env(XDG_CONFIG_HOME=xdg_td):
                    messages = call_handle_request(
                        {
                            "jsonrpc": "2.0",
                            "id": 4,
                            "method": "tools/call",
                            "params": {
                                "name": "sakura_deepseek_ask",
                                "arguments": {"prompt": "hello"},
                            },
                        }
                    )
            finally:
                os.chdir(orig_cwd)

        self.assertEqual(len(messages), 1)
        result = messages[0]["result"]
        self.assertTrue(result["isError"])
        self.assertIn("SAKURA_AI_TOKEN", result["content"][0]["text"])


if __name__ == "__main__":
    unittest.main()
