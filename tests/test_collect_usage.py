"""Behavior tests for package/contents/scripts/collect_usage.py."""

from __future__ import annotations

import importlib.util
import io
import json
import os
from pathlib import Path
import sqlite3
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import urllib.error


SCRIPT_PATH = Path(__file__).resolve().parent.parent / "package" / "contents" / "scripts" / "collect_usage.py"


def load_collector_module():
    spec = importlib.util.spec_from_file_location("collect_usage", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["collect_usage"] = module
    spec.loader.exec_module(module)
    return module


cu = load_collector_module()


def _make_executable(path: Path, body: str = "#!/bin/sh\nexit 0\n") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    path.chmod(0o755)
    return path


class BaseCollectorTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.cache_home = self.root / "cache"
        self.cache_home.mkdir()
        self.bin_dir = self.root / "bin"
        self.bin_dir.mkdir()

        self.base_env = {
            "HOME": str(self.home),
            "XDG_CACHE_HOME": str(self.cache_home),
            "PATH": str(self.bin_dir),
        }
        self.env_patcher = mock.patch.dict(os.environ, self.base_env, clear=True)
        self.env_patcher.start()
        self.addCleanup(self.env_patcher.stop)
        self.addCleanup(self.tmp.cleanup)


class AutoDetectionTests(BaseCollectorTestCase):
    def test_uninstalled_providers_are_omitted(self) -> None:
        payload = cu.collect_all(force=True, now_ms=1_800_000_000_000)
        self.assertEqual(payload["schemaVersion"], 1)
        self.assertEqual(payload["providers"], [])

    def test_claude_config_dir_env_is_respected(self) -> None:
        custom_dir = self.root / "custom-claude"
        custom_dir.mkdir()
        (custom_dir / ".credentials.json").write_text("{}", encoding="utf-8")
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(custom_dir)}):
            self.assertTrue(cu.detect_claude())

    def test_find_binary_checks_home_local_bin_when_path_omits_it(self) -> None:
        local_codex = _make_executable(self.home / ".local" / "bin" / "codex")
        local_agy = _make_executable(self.home / ".local" / "bin" / "agy")
        self.assertEqual(cu.find_binary("codex"), str(local_codex))
        self.assertEqual(cu.find_binary("agy"), str(local_agy))

    def test_codex_omitted_in_apikey_mode(self) -> None:
        _make_executable(self.bin_dir / "codex")
        codex_dir = self.home / ".codex"
        codex_dir.mkdir()
        (codex_dir / "auth.json").write_text(
            json.dumps({"auth_mode": "apikey", "OPENAI_API_KEY": "sk-test"}),
            encoding="utf-8",
        )
        self.assertFalse(cu.detect_codex())

    def test_codex_omitted_when_only_openai_api_key_without_tokens(self) -> None:
        _make_executable(self.bin_dir / "codex")
        codex_dir = self.home / ".codex"
        codex_dir.mkdir()
        (codex_dir / "auth.json").write_text(
            json.dumps({"auth_mode": None, "OPENAI_API_KEY": "sk-test"}),
            encoding="utf-8",
        )
        self.assertFalse(cu.detect_codex())

    def test_codex_detected_with_non_file_credentials_store(self) -> None:
        _make_executable(self.bin_dir / "codex")
        codex_dir = self.home / ".codex"
        codex_dir.mkdir()
        (codex_dir / "config.toml").write_text('cli_auth_credentials_store = "keyring"\n', encoding="utf-8")
        self.assertTrue(cu.detect_codex())

    def test_agy_detected_with_acp_token(self) -> None:
        _make_executable(self.bin_dir / "agy")
        token_file = self.home / ".gemini" / "antigravity-acp" / "antigravity-oauth-token"
        token_file.parent.mkdir(parents=True)
        token_file.write_text("dummy", encoding="utf-8")
        self.assertTrue(cu.detect_agy())


class ClaudeProviderTests(BaseCollectorTestCase):
    def _write_claude_creds(
        self,
        *,
        token: str = "secret-claude-token-xyz",
        expires_at: int = 1_900_000_000_000,
        refresh_expires_at: int = 1_950_000_000_000,
        subscription_type: str = "max",
        rate_limit_tier: str = "default_claude_max_5x",
        state_tier: str | None = None,
    ) -> None:
        claude_dir = self.home / ".claude"
        claude_dir.mkdir(exist_ok=True)
        (claude_dir / ".credentials.json").write_text(
            json.dumps(
                {
                    "claudeAiOauth": {
                        "accessToken": token,
                        "expiresAt": expires_at,
                        "refreshTokenExpiresAt": refresh_expires_at,
                        "subscriptionType": subscription_type,
                        "rateLimitTier": rate_limit_tier,
                    }
                }
            ),
            encoding="utf-8",
        )
        if state_tier is not None:
            (self.home / ".claude.json").write_text(
                json.dumps({"oauthAccount": {"organizationRateLimitTier": state_tier}}),
                encoding="utf-8",
            )

    def _mock_http_json(self, payload: dict):
        body = json.dumps(payload).encode("utf-8")
        cm = mock.MagicMock()
        cm.__enter__.return_value.read.return_value = body
        return cm

    def test_claude_fetch_normalizes_windows_plan_and_extra_limits(self) -> None:
        now_ms = 1_797_112_800_000  # 2026-12-12T22:00:00+00:00
        self._write_claude_creds(rate_limit_tier="default_claude_max_5x", state_tier="default_claude_max_20x")
        api_payload = {
            "five_hour": {"utilization": 14.26, "resets_at": "2026-12-13T03:00:00.123456+00:00"},
            "seven_day": {"utilization": 52.0, "resets_at": "2026-12-18T23:00:00+00:00"},
            "limits": [
                {"kind": "session", "group": "session", "percent": 14, "scope": None},
                {
                    "kind": "weekly_scoped",
                    "group": "weekly",
                    "percent": 33,
                    "resets_at": "2026-12-18T23:00:00+00:00",
                    "scope": {"model": {"display_name": "Fable"}},
                },
            ],
        }
        with mock.patch("urllib.request.urlopen", return_value=self._mock_http_json(api_payload)) as urlopen_mock:
            result = cu.collect_all(force=True, now_ms=now_ms)

        req = urlopen_mock.call_args.args[0]
        self.assertEqual(req.get_header("Anthropic-beta"), "oauth-2025-04-20")
        self.assertEqual(len(result["providers"]), 1)
        p = result["providers"][0]
        self.assertEqual(p["id"], "claude")
        self.assertEqual(p["plan"], "Max 20x")
        self.assertEqual(p["status"], "ok")
        self.assertEqual(p["fiveHour"]["usedPercent"], 14.3)
        self.assertEqual(p["weekly"]["usedPercent"], 52.0)
        self.assertEqual(len(p["extraLimits"]), 1)
        self.assertEqual(p["extraLimits"][0]["label"], "Fable Weekly")
        self.assertEqual(p["extraLimits"][0]["usedPercent"], 33.0)

        # Verify cache file permissions (0600) and no token leakage.
        cache_file = self.cache_home / "com.juanix.aiusage" / "claude.json"
        self.assertTrue(cache_file.is_file())
        self.assertEqual(stat.S_IMODE(cache_file.stat().st_mode), 0o600)
        cached_text = cache_file.read_text(encoding="utf-8")
        self.assertNotIn("secret-claude-token-xyz", cached_text)
        self.assertNotIn("secret-claude-token-xyz", json.dumps(result))

    def test_claude_expired_access_token_with_valid_refresh_returns_limits_paused(self) -> None:
        now_ms = 1_797_112_800_000
        self._write_claude_creds(expires_at=now_ms - 1000, refresh_expires_at=now_ms + 60_000)
        cu.write_cache(
            cu.ProviderUsage(
                id="claude",
                name="Claude",
                short_label="CL",
                plan="Max 5x",
                status=cu.ProviderStatus.OK,
                fetched_at_ms=now_ms - 10_000,
                five_hour=cu.UsageWindow("5-hour", 40.0, "2026-12-13T03:00:00+00:00"),
                weekly=cu.UsageWindow("Weekly", 12.0, "2026-12-18T23:00:00+00:00"),
            )
        )
        with mock.patch("urllib.request.urlopen") as urlopen_mock:
            result = cu.collect_all(force=True, now_ms=now_ms)

        urlopen_mock.assert_not_called()
        p = result["providers"][0]
        self.assertEqual(p["status"], "limits_paused")
        self.assertEqual(p["statusText"], "Limits paused")
        self.assertIn("Start Claude Code", p["helpText"])
        self.assertEqual(p["fiveHour"]["usedPercent"], 40.0)

    def test_claude_expired_access_and_refresh_returns_auth_expired(self) -> None:
        now_ms = 1_797_112_800_000
        self._write_claude_creds(expires_at=now_ms - 5000, refresh_expires_at=now_ms - 1000)
        result = cu.collect_all(force=True, now_ms=now_ms)
        p = result["providers"][0]
        self.assertEqual(p["status"], "auth_expired")
        self.assertEqual(p["statusText"], "Sign-in expired")

    def test_claude_http_429_fresh_and_stale_cache_behavior(self) -> None:
        base_ms = 1_797_112_800_000
        self._write_claude_creds()
        cu.write_cache(
            cu.ProviderUsage(
                id="claude",
                name="Claude",
                short_label="CL",
                plan="Max 5x",
                status=cu.ProviderStatus.OK,
                fetched_at_ms=base_ms,
                five_hour=cu.UsageWindow("5-hour", 25.0, "2026-12-13T05:00:00+00:00"),
                weekly=cu.UsageWindow("Weekly", 10.0, "2026-12-18T23:00:00+00:00"),
            )
        )
        err_429 = urllib.error.HTTPError(cu.CLAUDE_USAGE_URL, 429, "Too Many Requests", {}, io.BytesIO(b""))

        with mock.patch("urllib.request.urlopen", side_effect=err_429):
            fresh = cu.collect_all(force=True, now_ms=base_ms + 300_000)["providers"][0]
            stale = cu.collect_all(force=True, now_ms=base_ms + 901_000)["providers"][0]

        self.assertEqual(fresh["status"], "ok")
        self.assertFalse(fresh["stale"])
        self.assertEqual(fresh["fiveHour"]["usedPercent"], 25.0)

        self.assertEqual(stale["status"], "stale")
        self.assertTrue(stale["stale"])

    def test_claude_http_401_returns_auth_expired(self) -> None:
        now_ms = 1_797_112_800_000
        self._write_claude_creds()
        err_401 = urllib.error.HTTPError(cu.CLAUDE_USAGE_URL, 401, "Unauthorized", {}, io.BytesIO(b""))
        with mock.patch("urllib.request.urlopen", side_effect=err_401):
            p = cu.collect_all(force=True, now_ms=now_ms)["providers"][0]
        self.assertEqual(p["status"], "auth_expired")

    def test_claude_network_error_falls_back_to_stale_or_error(self) -> None:
        now_ms = 1_797_112_800_000
        self._write_claude_creds()
        with mock.patch("urllib.request.urlopen", side_effect=urllib.error.URLError("offline")):
            no_cache = cu.collect_all(force=True, now_ms=now_ms)["providers"][0]
        self.assertEqual(no_cache["status"], "error")

        cu.write_cache(
            cu.ProviderUsage(
                id="claude",
                name="Claude",
                short_label="CL",
                plan="Max 5x",
                status=cu.ProviderStatus.OK,
                fetched_at_ms=now_ms - 120_000,
                five_hour=cu.UsageWindow("5-hour", 19.0, "2026-12-13T05:00:00+00:00"),
            )
        )
        with mock.patch("urllib.request.urlopen", side_effect=urllib.error.URLError("offline")):
            with_cache = cu.collect_all(force=True, now_ms=now_ms)["providers"][0]
        self.assertEqual(with_cache["status"], "stale")
        self.assertTrue(with_cache["stale"])
        self.assertEqual(with_cache["fiveHour"]["usedPercent"], 19.0)


class CodexProviderTests(BaseCollectorTestCase):
    def _setup_fake_codex(self, response_obj: dict) -> None:
        codex_dir = self.home / ".codex"
        codex_dir.mkdir(exist_ok=True)
        (codex_dir / "auth.json").write_text(
            json.dumps({"auth_mode": "chatgpt", "tokens": {"access_token": "tok"}}),
            encoding="utf-8",
        )
        script = f"""#!{sys.executable}
import json, sys
for line in sys.stdin:
    msg = json.loads(line)
    if msg.get("id") == 1:
        print(json.dumps({{"id": 1, "result": {{"ok": True}}}}), flush=True)
    elif msg.get("id") == 2:
        print(json.dumps({json.dumps(response_obj)}), flush=True)
        break
"""
        _make_executable(self.bin_dir / "codex", script)

    def test_codex_app_server_probe_and_extra_limits(self) -> None:
        now_ms = 1_797_112_800_000
        rpc_resp = {
            "id": 2,
            "result": {
                "rateLimitsByLimitId": {
                    "codex": {
                        "limitId": "codex",
                        "planType": "prolite",
                        "primary": {"usedPercent": 47, "windowDurationMins": 300, "resetsAt": 1797146717},
                        "secondary": {"usedPercent": 23, "windowDurationMins": 10080, "resetsAt": 1797676669},
                    },
                    "codex_fast": {
                        "limitId": "codex_fast",
                        "limitName": "Fast",
                        "primary": {"usedPercent": 80, "windowDurationMins": 300, "resetsAt": 1797146717},
                    },
                }
            },
        }
        self._setup_fake_codex(rpc_resp)
        result = cu.collect_all(force=True, now_ms=now_ms)
        self.assertEqual(len(result["providers"]), 1)
        p = result["providers"][0]
        self.assertEqual(p["id"], "codex")
        self.assertEqual(p["plan"], "Pro 100")
        self.assertEqual(p["status"], "ok")
        self.assertEqual(p["fiveHour"]["usedPercent"], 47.0)
        self.assertEqual(p["weekly"]["usedPercent"], 23.0)
        self.assertEqual(len(p["extraLimits"]), 1)
        self.assertEqual(p["extraLimits"][0]["label"], "Fast 5h")
        self.assertEqual(p["extraLimits"][0]["usedPercent"], 80.0)

    def test_codex_plan_type_mapping_and_fallback(self) -> None:
        self.assertEqual(cu.format_codex_plan("plus"), "Plus")
        self.assertEqual(cu.format_codex_plan("pro"), "Pro 200")
        self.assertEqual(cu.format_codex_plan("promax"), "Pro 500")
        self.assertEqual(cu.format_codex_plan("team"), "Business")
        self.assertEqual(cu.format_codex_plan("business"), "Enterprise")
        self.assertEqual(cu.format_codex_plan("custom_tier"), "Custom Tier")

    def test_codex_rpc_auth_error_returns_auth_expired(self) -> None:
        now_ms = 1_797_112_800_000
        self._setup_fake_codex({"id": 2, "error": {"code": -32000, "message": "401 unauthorized"}})
        p = cu.collect_all(force=True, now_ms=now_ms)["providers"][0]
        self.assertEqual(p["status"], "auth_expired")


class AgyProviderTests(BaseCollectorTestCase):
    def _setup_agy_token(self) -> None:
        tok = self.home / ".gemini" / "antigravity-cli" / "antigravity-oauth-token"
        tok.parent.mkdir(parents=True, exist_ok=True)
        tok.write_text("dummy", encoding="utf-8")

    def test_agy_parses_primary_and_extra_groups(self) -> None:
        now_ms = 1_797_112_800_000
        self._setup_agy_token()
        agy_json = {
            "status": "SUCCESS",
            "command": {
                "name": "usage",
                "data": {
                    "groups": [
                        {
                            "name": "Gemini Models",
                            "buckets": [
                                {
                                    "window": "weekly",
                                    "remaining_fraction": 0.875,
                                    "reset_time": "2026-12-18T00:28:01Z",
                                },
                                {
                                    "window": "5h",
                                    "remaining_fraction": 0.4,
                                    "reset_time": "2026-12-13T07:47:22Z",
                                },
                            ],
                        },
                        {
                            "name": "Claude and GPT models",
                            "buckets": [
                                {"window": "weekly", "remaining_fraction": 0.9},
                                {"window": "5h", "remaining_fraction": 1.0},
                            ],
                        },
                    ]
                },
            },
        }
        _make_executable(
            self.bin_dir / "agy",
            f"#!{sys.executable}\nimport json\nprint(json.dumps({json.dumps(agy_json)}))\n",
        )
        result = cu.collect_all(force=True, now_ms=now_ms)
        self.assertEqual(len(result["providers"]), 1)
        p = result["providers"][0]
        self.assertEqual(p["id"], "agy")
        self.assertEqual(p["plan"], "Gemini")
        self.assertEqual(p["status"], "ok")
        self.assertEqual(p["fiveHour"]["usedPercent"], 60.0)
        self.assertEqual(p["weekly"]["usedPercent"], 12.5)
        self.assertEqual(
            [(w["label"], w["usedPercent"]) for w in p["extraLimits"]],
            [("Claude/GPT 5h", 0.0), ("Claude/GPT Weekly", 10.0)],
        )

    def test_agy_failure_uses_stale_cache_when_available(self) -> None:
        now_ms = 1_797_112_800_000
        self._setup_agy_token()
        _make_executable(self.bin_dir / "agy", "#!/bin/sh\necho boom >&2\nexit 1\n")
        cu.write_cache(
            cu.ProviderUsage(
                id="agy",
                name="AGY",
                short_label="AG",
                plan="Gemini",
                status=cu.ProviderStatus.OK,
                fetched_at_ms=now_ms - 120_000,
                five_hour=cu.UsageWindow("5-hour", 30.0, "2026-12-13T07:47:22+00:00"),
            )
        )
        p = cu.collect_all(force=True, now_ms=now_ms)["providers"][0]
        self.assertEqual(p["status"], "stale")
        self.assertTrue(p["stale"])
        self.assertEqual(p["fiveHour"]["usedPercent"], 30.0)


class OpenCodeGoProviderTests(BaseCollectorTestCase):
    def _write_console_credential(
        self,
        *,
        access: str = "console-secret-token",
        expires: int = 1_900_000_000_000,
        org_id: str = "org_test",
    ) -> None:
        db_dir = self.home / ".local" / "share" / "opencode"
        db_dir.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(db_dir / "opencode.db")
        conn.execute(
            "CREATE TABLE credential (integration_id TEXT, value TEXT, active INTEGER, time_updated INTEGER)"
        )
        conn.execute(
            "INSERT INTO credential VALUES (?, ?, ?, ?)",
            (
                "opencode",
                json.dumps(
                    {
                        "type": "oauth",
                        "access": access,
                        "expires": expires,
                        "metadata": {
                            "server": "https://opencode.ai/console",
                            "orgID": org_id,
                        },
                    }
                ),
                1,
                2,
            ),
        )
        conn.commit()
        conn.close()

    def _write_auth_json(self, key: str = "go-secret-api-key") -> None:
        data_dir = self.home / ".local" / "share" / "opencode"
        data_dir.mkdir(parents=True, exist_ok=True)
        (data_dir / "auth.json").write_text(
            json.dumps({"opencode-go": {"type": "api", "key": key}}),
            encoding="utf-8",
        )

    def _mock_http_json(self, payload: dict):
        body = json.dumps(payload).encode("utf-8")
        cm = mock.MagicMock()
        cm.__enter__.return_value.read.return_value = body
        return cm

    def test_opencode_go_console_credential_parses_windows_and_monthly_limit(self) -> None:
        now_ms = 1_797_112_800_000
        self._write_console_credential(expires=now_ms + 3_600_000)
        console_payload = {
            "product": "go",
            "access": {
                "endsAt": "2027-01-27T00:57:42.000Z",
                "meters": {
                    "fiveHour": {
                        "limitMicroCents": "1200000000",
                        "usedMicroCents": "300000000",
                        "resetsAt": "2026-12-13T03:00:00.000Z",
                    },
                    "week": {
                        "limitMicroCents": "3000000000",
                        "usedMicroCents": "1200000000",
                        "resetsAt": "2026-12-18T00:00:00.000Z",
                    },
                    "month": {
                        "limitMicroCents": "6000000000",
                        "usedMicroCents": "600000000",
                        "resetsAt": "2027-01-27T00:57:42.000Z",
                    },
                },
            },
        }
        with mock.patch("urllib.request.urlopen", return_value=self._mock_http_json(console_payload)) as urlopen_mock:
            result = cu.collect_all(force=True, now_ms=now_ms)

        req = urlopen_mock.call_args.args[0]
        self.assertEqual(req.full_url, "https://opencode.ai/console/api/go/status")
        self.assertEqual(req.get_header("Authorization"), "Bearer console-secret-token")
        self.assertEqual(req.get_header("X-org-id"), "org_test")
        self.assertEqual(len(result["providers"]), 1)
        p = result["providers"][0]
        self.assertEqual(p["id"], "opencode-go")
        self.assertEqual(p["name"], "OpenCode Go")
        self.assertEqual(p["plan"], "Go")
        self.assertEqual(p["status"], "ok")
        self.assertEqual(p["fiveHour"]["usedPercent"], 25.0)
        self.assertEqual(p["weekly"]["usedPercent"], 40.0)
        self.assertEqual(
            [(w["label"], w["usedPercent"]) for w in p["extraLimits"]],
            [("Monthly", 10.0)],
        )
        self.assertEqual(p["fiveHour"]["resetsAt"], "2026-12-13T03:00:00+00:00")

        cache_file = self.cache_home / "com.juanix.aiusage" / "opencode-go.json"
        self.assertEqual(stat.S_IMODE(cache_file.stat().st_mode), 0o600)
        self.assertNotIn("console-secret-token", cache_file.read_text(encoding="utf-8"))

    def test_opencode_go_console_not_subscribed_is_omitted(self) -> None:
        now_ms = 1_797_112_800_000
        self._write_console_credential(expires=now_ms + 3_600_000)
        err = urllib.error.HTTPError(
            "https://opencode.ai/console/api/go/status", 404, "Not Found", {}, io.BytesIO(b"")
        )
        with mock.patch("urllib.request.urlopen", side_effect=err):
            result = cu.collect_all(force=True, now_ms=now_ms)
        self.assertEqual(result["providers"], [])

    def test_opencode_go_api_key_fallback_parses_usage_endpoint(self) -> None:
        now_ms = 1_797_112_800_000
        self._write_console_credential(expires=now_ms - 1_000)
        self._write_auth_json()
        usage_payload = {
            "usage": {
                "rolling": {
                    "status": "ok",
                    "percent": 14.26,
                    "resetsAt": "2026-12-13T03:00:00+00:00",
                },
                "weekly": {
                    "status": "rate-limited",
                    "percent": 52,
                    "resetsAt": "2026-12-18T00:00:00+00:00",
                },
                "monthly": {
                    "status": "ok",
                    "percent": 33.3,
                    "resetsAt": "2027-01-27T00:57:42+00:00",
                },
            }
        }
        with mock.patch("urllib.request.urlopen", return_value=self._mock_http_json(usage_payload)) as urlopen_mock:
            result = cu.collect_all(force=True, now_ms=now_ms)

        req = urlopen_mock.call_args.args[0]
        self.assertEqual(req.full_url, cu.OPENCODE_GO_USAGE_URL)
        self.assertEqual(req.get_header("Authorization"), "Bearer go-secret-api-key")
        p = result["providers"][0]
        self.assertEqual(p["fiveHour"]["usedPercent"], 14.3)
        self.assertEqual(p["weekly"]["usedPercent"], 100.0)
        self.assertEqual(p["extraLimits"][0]["label"], "Monthly")
        self.assertEqual(p["extraLimits"][0]["usedPercent"], 33.3)

    def test_opencode_go_expired_console_without_key_returns_auth_expired(self) -> None:
        now_ms = 1_797_112_800_000
        self._write_console_credential(expires=now_ms - 1_000)
        result = cu.collect_all(force=True, now_ms=now_ms)
        p = result["providers"][0]
        self.assertEqual(p["status"], "auth_expired")
        self.assertIn("opencode auth login opencode", p["helpText"])

    def test_opencode_go_expired_api_key_returns_auth_expired(self) -> None:
        now_ms = 1_797_112_800_000
        self._write_auth_json()
        err = urllib.error.HTTPError(cu.OPENCODE_GO_USAGE_URL, 401, "Unauthorized", {}, io.BytesIO(b""))
        with mock.patch("urllib.request.urlopen", side_effect=err):
            p = cu.collect_all(force=True, now_ms=now_ms)["providers"][0]
        self.assertEqual(p["status"], "auth_expired")
        self.assertIn("API key", p["helpText"])


class CachingAndOrderingTests(BaseCollectorTestCase):
    def test_cache_hit_and_elapsed_window_reset(self) -> None:
        now_ms = 1_797_112_800_000  # 2026-12-12T22:00:00+00:00
        claude_dir = self.home / ".claude"
        claude_dir.mkdir()
        (claude_dir / ".credentials.json").write_text("{}", encoding="utf-8")

        cu.write_cache(
            cu.ProviderUsage(
                id="claude",
                name="Claude",
                short_label="CL",
                plan="Max 5x",
                status=cu.ProviderStatus.OK,
                fetched_at_ms=now_ms - 15_000,
                five_hour=cu.UsageWindow("5-hour", 88.0, "2026-12-12T21:59:00+00:00"),  # elapsed
                weekly=cu.UsageWindow("Weekly", 44.0, "2026-12-18T23:00:00+00:00"),  # future
            )
        )
        with mock.patch("urllib.request.urlopen") as urlopen_mock:
            result = cu.collect_all(force=False, cache_seconds=60, now_ms=now_ms)

        urlopen_mock.assert_not_called()
        p = result["providers"][0]
        self.assertEqual(p["fiveHour"]["usedPercent"], 0.0)
        self.assertEqual(p["weekly"]["usedPercent"], 44.0)

    def test_parallel_execution_preserves_canonical_provider_order(self) -> None:
        now_ms = 1_797_112_800_000

        def make_usage(pid: str, name: str, short: str):
            return cu.ProviderUsage(
                id=pid,
                name=name,
                short_label=short,
                status=cu.ProviderStatus.OK,
                fetched_at_ms=now_ms,
            )

        fake_specs = (
            cu.ProviderSpec("claude", "Claude", "CL", lambda: True, lambda c, t: make_usage("claude", "Claude", "CL")),
            cu.ProviderSpec("codex", "Codex", "CX", lambda: True, lambda c, t: make_usage("codex", "Codex", "CX")),
            cu.ProviderSpec("agy", "AGY", "AG", lambda: True, lambda c, t: make_usage("agy", "AGY", "AG")),
        )
        with mock.patch.object(cu, "PROVIDERS", fake_specs):
            result = cu.collect_all(force=True, now_ms=now_ms)
        self.assertEqual([p["id"] for p in result["providers"]], ["claude", "codex", "agy"])

    def test_cli_main_outputs_valid_json(self) -> None:
        proc = subprocess.run(
            [sys.executable, str(SCRIPT_PATH), "--force", "--cache-seconds", "30"],
            capture_output=True,
            text=True,
            env=self.base_env,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["schemaVersion"], 1)
        self.assertEqual(data["providers"], [])


if __name__ == "__main__":
    unittest.main()
