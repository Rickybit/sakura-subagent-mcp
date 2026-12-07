"""client.py のテスト（ネットワーク呼び出しは一切しない）。

urlopen はモジュール `sakura_subagent_mcp.client` 上でフェイクに差し替える。
"""

from __future__ import annotations

import contextlib
import email.message
import io
import json
import os
import unittest
import urllib.error
from unittest import mock

from sakura_subagent_mcp import client
from sakura_subagent_mcp.client import (
    DEFAULT_MAX_TOKENS,
    DEFAULT_TIMEOUT,
    MAX_OUTPUT_TOKENS,
    MAX_RETRIES,
    SakuraAIEngineClient,
    clamp_max_tokens,
)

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


class FakeResponse:
    """urlopen の戻り値として使える最小限のコンテキストマネージャ。"""

    def __init__(self, body: bytes = b'{"choices": []}') -> None:
        self._body = body

    def __enter__(self) -> "FakeResponse":
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        return False

    def read(self) -> bytes:
        return self._body


class ClampMaxTokensTests(unittest.TestCase):
    """clamp_max_tokens の丸め処理。"""

    def test_none_returns_default(self) -> None:
        """None は DEFAULT_MAX_TOKENS。"""
        self.assertEqual(clamp_max_tokens(None), DEFAULT_MAX_TOKENS)

    def test_zero_becomes_one(self) -> None:
        """0 は下限の 1 に丸められる。"""
        self.assertEqual(clamp_max_tokens(0), 1)

    def test_huge_value_is_capped(self) -> None:
        """上限を超える値は MAX_OUTPUT_TOKENS に丸められる。"""
        self.assertEqual(clamp_max_tokens(50000), MAX_OUTPUT_TOKENS)

    def test_normal_value_is_unchanged(self) -> None:
        """範囲内の値はそのまま。"""
        self.assertEqual(clamp_max_tokens(1000), 1000)


class ClientInitTests(unittest.TestCase):
    """SakuraAIEngineClient の初期化。"""

    def test_empty_token_raises_value_error(self) -> None:
        """トークンが無ければ ValueError（環境変数も空にしておく）。"""
        with clean_env():
            with self.assertRaises(ValueError) as ctx:
                SakuraAIEngineClient(token="")
        self.assertIn("SAKURA_AI_TOKEN", str(ctx.exception))

    def test_default_timeout_is_long_enough(self) -> None:
        """既定タイムアウトは 300 秒より長い。"""
        self.assertGreater(DEFAULT_TIMEOUT, 300)


class ChatPayloadTests(unittest.TestCase):
    """chat() が送る JSON ボディとヘッダをネットワーク無しで検証する。"""

    def test_payload_and_headers(self) -> None:
        """max_tokens は丸められ、Authorization は Bearer トークンになる。"""
        captured: dict[str, object] = {}

        def fake_urlopen(req, timeout=None):
            captured["request"] = req
            captured["timeout"] = timeout
            return FakeResponse()

        with clean_env():
            engine = SakuraAIEngineClient(token="test-token")
            with mock.patch(
                "sakura_subagent_mcp.client.urllib.request.urlopen", side_effect=fake_urlopen
            ):
                result = engine.chat(
                    [{"role": "user", "content": "hello"}], max_tokens=99999
                )

        self.assertEqual(result, {"choices": []})

        req = captured["request"]
        body = json.loads(req.data.decode("utf-8"))
        self.assertEqual(body["max_tokens"], MAX_OUTPUT_TOKENS)
        self.assertEqual(body["messages"], [{"role": "user", "content": "hello"}])
        self.assertFalse(body["stream"])
        self.assertEqual(req.get_header("Authorization"), "Bearer test-token")
        self.assertEqual(req.get_header("Content-type"), "application/json")
        self.assertEqual(req.get_method(), "POST")
        self.assertTrue(req.full_url.endswith("/chat/completions"))


class RetryTests(unittest.TestCase):
    """429 などの一時的エラーに対する再試行（ネットワーク・実スリープ無し）。"""

    URL = "https://api.example.com/v1/chat/completions"

    def _http_error(self, code: int, hdrs=None) -> urllib.error.HTTPError:
        body = b'{"error":{"message":"rate limit exceeded"}}'
        return urllib.error.HTTPError(self.URL, code, "error", hdrs, io.BytesIO(body))

    def _run_chat(self, side_effect):
        """urlopen と time.sleep を差し替えて chat() を実行する。"""
        engine = SakuraAIEngineClient(token="test-token")
        with clean_env(), mock.patch(
            "sakura_subagent_mcp.client.urllib.request.urlopen", side_effect=side_effect
        ) as urlopen, mock.patch(
            "sakura_subagent_mcp.client.time.sleep"
        ) as sleep, mock.patch(
            "sys.stderr", new=io.StringIO()
        ):
            result = engine.chat([{"role": "user", "content": "hello"}])
        return result, urlopen, sleep

    def test_429_is_retried_then_succeeds(self) -> None:
        """429 が2回続いても3回目で成功すれば結果を返す。"""
        calls = {"n": 0}

        def fake_urlopen(req, timeout=None):
            calls["n"] += 1
            if calls["n"] <= 2:
                raise self._http_error(429)
            return FakeResponse()

        result, urlopen, sleep = self._run_chat(fake_urlopen)

        self.assertEqual(result, {"choices": []})
        self.assertEqual(urlopen.call_count, 3)
        self.assertEqual(sleep.call_count, 2)

    def test_429_always_raises_runtime_error(self) -> None:
        """毎回 429 なら MAX_RETRIES 回再試行したうえで RuntimeError。"""
        def fake_urlopen(req, timeout=None):
            raise self._http_error(429)

        engine = SakuraAIEngineClient(token="test-token")
        with clean_env(), mock.patch(
            "sakura_subagent_mcp.client.urllib.request.urlopen", side_effect=fake_urlopen
        ) as urlopen, mock.patch(
            "sakura_subagent_mcp.client.time.sleep"
        ) as sleep, mock.patch(
            "sys.stderr", new=io.StringIO()
        ):
            with self.assertRaises(RuntimeError) as ctx:
                engine.chat([{"role": "user", "content": "hello"}])

        self.assertIn("429", str(ctx.exception))
        self.assertEqual(urlopen.call_count, MAX_RETRIES + 1)
        self.assertEqual(sleep.call_count, MAX_RETRIES)

    def test_400_is_not_retried(self) -> None:
        """再試行対象外の 400 は即座に RuntimeError。"""
        def fake_urlopen(req, timeout=None):
            raise self._http_error(400)

        engine = SakuraAIEngineClient(token="test-token")
        with clean_env(), mock.patch(
            "sakura_subagent_mcp.client.urllib.request.urlopen", side_effect=fake_urlopen
        ) as urlopen, mock.patch(
            "sakura_subagent_mcp.client.time.sleep"
        ) as sleep, mock.patch(
            "sys.stderr", new=io.StringIO()
        ):
            with self.assertRaises(RuntimeError) as ctx:
                engine.chat([{"role": "user", "content": "hello"}])

        self.assertIn("400", str(ctx.exception))
        self.assertEqual(urlopen.call_count, 1)
        sleep.assert_not_called()

    def test_retry_after_header_is_honored(self) -> None:
        """Retry-After: 5 が指定されれば 5 秒待つ。"""
        hdrs = email.message.Message()
        hdrs["Retry-After"] = "5"
        calls = {"n": 0}

        def fake_urlopen(req, timeout=None):
            calls["n"] += 1
            if calls["n"] == 1:
                raise self._http_error(429, hdrs)
            return FakeResponse()

        result, urlopen, sleep = self._run_chat(fake_urlopen)

        self.assertEqual(result, {"choices": []})
        self.assertEqual(urlopen.call_count, 2)
        sleep.assert_called_once_with(5.0)


if __name__ == "__main__":
    unittest.main()
