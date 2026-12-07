"""config.py のテスト（.env の探索・読み込み）。

ネットワークは一切使わない。開発者の実環境や本物の .env が混ざらないよう、
各テストは clean_env() で SAKURA_* / XDG_CONFIG_HOME を明示的に取り除き、
カレントディレクトリ依存のテストは一時ディレクトリへ chdir する。
"""

from __future__ import annotations

import contextlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sakura_subagent_mcp import config

# テスト中に必ず取り除く環境変数（実環境・実 .env のリーク防止）
_ENV_KEYS = (
    "SAKURA_AI_TOKEN",
    "SAKURA_AI_BASE_URL",
    "SAKURA_AI_MODEL",
    "SAKURA_ENV_FILE",
    "XDG_CONFIG_HOME",
)


@contextlib.contextmanager
def clean_env(**overrides: str):
    """環境変数を隔離する（overrides 以外の SAKURA_* は削除）。"""
    with mock.patch.dict(os.environ, overrides, clear=False):
        for key in _ENV_KEYS:
            os.environ.pop(key, None)
        os.environ.update(overrides)
        yield


class EnvFileDiscoveryTests(unittest.TestCase):
    """find_env_file / load_settings の探索順と優先順位。"""

    def setUp(self) -> None:
        self._orig_cwd = os.getcwd()
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmpdir = Path(self._tmp.name)
        os.chdir(self.tmpdir)
        self.addCleanup(os.chdir, self._orig_cwd)

    def _make_xdg_env(self, content: str) -> Path:
        """XDG_CONFIG_HOME 相当のディレクトリを作り、その .env パスを返す。"""
        xdg = tempfile.TemporaryDirectory()
        self.addCleanup(xdg.cleanup)
        xdg_path = Path(xdg.name)
        env_dir = xdg_path / config.APP_NAME
        env_dir.mkdir(parents=True, exist_ok=True)
        (env_dir / ".env").write_text(content, encoding="utf-8")
        return xdg_path

    def test_explicit_env_file_is_used(self) -> None:
        """SAKURA_ENV_FILE で指定したファイルが使われる。"""
        env_path = self.tmpdir / "custom.env"
        env_path.write_text("SAKURA_AI_TOKEN=explicit-token\n", encoding="utf-8")

        with clean_env(SAKURA_ENV_FILE=str(env_path)):
            self.assertEqual(config.find_env_file(), env_path)
            settings = config.load_settings()

        self.assertEqual(settings.token, "explicit-token")
        self.assertEqual(settings.env_file, env_path)

    def test_cwd_dotenv_is_used(self) -> None:
        """SAKURA_ENV_FILE が無ければカレントディレクトリの .env が使われる。"""
        (self.tmpdir / ".env").write_text("SAKURA_AI_TOKEN=cwd-token\n", encoding="utf-8")

        with clean_env():
            self.assertEqual(config.find_env_file(), Path.cwd() / ".env")
            settings = config.load_settings()

        self.assertEqual(settings.token, "cwd-token")
        self.assertEqual(settings.env_file, Path.cwd() / ".env")

    def test_xdg_config_env_file_is_used(self) -> None:
        """cwd に .env が無ければ XDG_CONFIG_HOME 配下の .env が使われる。"""
        xdg = self._make_xdg_env("SAKURA_AI_TOKEN=xdg-token\n")
        expected = xdg / config.APP_NAME / ".env"

        with clean_env(XDG_CONFIG_HOME=str(xdg)):
            self.assertEqual(config.find_env_file(), expected)
            settings = config.load_settings()

        self.assertEqual(settings.token, "xdg-token")
        self.assertEqual(settings.env_file, expected)

    def test_cwd_dotenv_wins_over_xdg(self) -> None:
        """cwd の .env は XDG の .env より優先される。"""
        (self.tmpdir / ".env").write_text("SAKURA_AI_TOKEN=cwd-token\n", encoding="utf-8")
        xdg = self._make_xdg_env("SAKURA_AI_TOKEN=xdg-token\n")

        with clean_env(XDG_CONFIG_HOME=str(xdg)):
            settings = config.load_settings()

        self.assertEqual(settings.token, "cwd-token")
        self.assertEqual(settings.env_file, Path.cwd() / ".env")

    def test_environment_variable_overrides_dotenv(self) -> None:
        """環境変数 SAKURA_AI_TOKEN は .env の値より優先される。"""
        (self.tmpdir / ".env").write_text("SAKURA_AI_TOKEN=dotenv-token\n", encoding="utf-8")

        with clean_env(SAKURA_AI_TOKEN="env-token"):
            settings = config.load_settings()

        self.assertEqual(settings.token, "env-token")

    def test_model_override_wins_over_env_model(self) -> None:
        """model_override 引数は SAKURA_AI_MODEL より優先される。"""
        (self.tmpdir / ".env").write_text("SAKURA_AI_MODEL=dotenv-model\n", encoding="utf-8")

        with clean_env():
            self.assertEqual(config.load_settings().model, "dotenv-model")
            self.assertEqual(config.load_settings("override-model").model, "override-model")

        with clean_env(SAKURA_AI_MODEL="env-model"):
            self.assertEqual(config.load_settings().model, "env-model")
            self.assertEqual(config.load_settings("override-model").model, "override-model")

    def test_defaults_are_used_when_nothing_is_set(self) -> None:
        """何も設定されていなければ DEFAULT_BASE_URL / DEFAULT_MODEL になる。"""
        # ~/.config の実 .env を拾わないよう XDG_CONFIG_HOME を空ディレクトリに向ける
        xdg = tempfile.TemporaryDirectory()
        self.addCleanup(xdg.cleanup)

        with clean_env(XDG_CONFIG_HOME=xdg.name):
            settings = config.load_settings()

        self.assertEqual(settings.base_url, config.DEFAULT_BASE_URL)
        self.assertEqual(settings.model, config.DEFAULT_MODEL)

    def test_nothing_found(self) -> None:
        """どこにも .env が無ければ token は空・env_file は None。"""
        xdg = tempfile.TemporaryDirectory()
        self.addCleanup(xdg.cleanup)

        with clean_env(XDG_CONFIG_HOME=xdg.name):
            self.assertIsNone(config.find_env_file())
            settings = config.load_settings()
            message = config.missing_token_message()

        self.assertEqual(settings.token, "")
        self.assertIsNone(settings.env_file)
        self.assertIn("SAKURA_AI_TOKEN", message)
        # 探索したパスがメッセージに列挙されている
        self.assertIn(str(Path.cwd() / ".env"), message)
        self.assertIn(str(Path(xdg.name) / config.APP_NAME / ".env"), message)


class ParseDotenvFileTests(unittest.TestCase):
    """parse_dotenv_file のクォート・コメント処理。"""

    def test_quotes_and_comments_are_parsed(self) -> None:
        """ダブルクォート・シングルクォート・コメント行を解釈する。"""
        with tempfile.TemporaryDirectory() as td:
            env_path = Path(td) / ".env"
            env_path.write_text(
                "# これはコメント\n"
                "\n"
                'SAKURA_AI_TOKEN="abc"\n'
                "SAKURA_AI_MODEL='abc'\n"
                "SAKURA_AI_BASE_URL=https://example.test/v1\n"
                "  SPACED  =  value with spaces  \n"
                "NO_EQUALS_LINE\n",
                encoding="utf-8",
            )
            values = config.parse_dotenv_file(env_path)

        self.assertEqual(values["SAKURA_AI_TOKEN"], "abc")
        self.assertEqual(values["SAKURA_AI_MODEL"], "abc")
        self.assertEqual(values["SAKURA_AI_BASE_URL"], "https://example.test/v1")
        self.assertEqual(values["SPACED"], "value with spaces")
        self.assertNotIn("NO_EQUALS_LINE", values)
        self.assertEqual(len(values), 4)

    def test_missing_file_returns_empty_dict(self) -> None:
        """存在しないファイルは空の dict になる。"""
        with tempfile.TemporaryDirectory() as td:
            values = config.parse_dotenv_file(Path(td) / "no-such.env")
        self.assertEqual(values, {})


if __name__ == "__main__":
    unittest.main()
