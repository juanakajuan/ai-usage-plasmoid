#!/usr/bin/env python3
"""Collect AI provider usage limits (Claude, Codex, AGY, OpenCode Go) as normalized JSON."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import json
import os
import re
import select
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from typing import Any, Callable, Optional
import urllib.error
import urllib.request


SCHEMA_VERSION = 1
DEFAULT_CACHE_SECONDS = 60
CLAUDE_429_FRESH_SECONDS = 900
CLAUDE_USAGE_URL = "https://api.anthropic.com/api/oauth/usage"
CLAUDE_BETA_HEADER = "oauth-2025-04-20"
CLAUDE_HTTP_TIMEOUT = 10
CODEX_RPC_TIMEOUT = 8.0
AGY_CMD_TIMEOUT = 12
OPENCODE_GO_CONSOLE_URL = "https://opencode.ai/console/api/go/status"
OPENCODE_GO_USAGE_URL = "https://opencode.ai/zen/go/v1/usage"
OPENCODE_HTTP_TIMEOUT = 10

CODEX_PLAN_NAMES: dict[str, str] = {
    "free": "Free",
    "go": "Go",
    "plus": "Plus",
    "pro": "Pro 200",
    "prolite": "Pro 100",
    "promax": "Pro 500",
    "team": "Business",
    "business": "Enterprise",
    "enterprise": "Enterprise",
}

CLAUDE_SUBSCRIPTION_NAMES: dict[str, str] = {
    "free": "Free",
    "pro": "Pro",
    "max": "Max",
    "team": "Team",
    "enterprise": "Enterprise",
}


class ProviderStatus(str, Enum):
    OK = "ok"
    STALE = "stale"
    AUTH_EXPIRED = "auth_expired"
    LIMITS_PAUSED = "limits_paused"
    ERROR = "error"


@dataclass(frozen=True)
class UsageWindow:
    label: str
    used_percent: float
    resets_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "label": self.label,
            "usedPercent": self.used_percent,
            "resetsAt": self.resets_at,
        }

    @classmethod
    def from_dict(cls, raw: Any) -> Optional["UsageWindow"]:
        if not isinstance(raw, dict):
            return None
        label = raw.get("label")
        used = raw.get("usedPercent")
        if not isinstance(label, str) or not isinstance(used, (int, float)):
            return None
        resets_at = raw.get("resetsAt")
        return cls(
            label=label,
            used_percent=clamp_percent(float(used)),
            resets_at=resets_at if isinstance(resets_at, str) else "",
        )


@dataclass(frozen=True)
class ProviderUsage:
    id: str
    name: str
    short_label: str
    plan: str = ""
    status: ProviderStatus = ProviderStatus.OK
    status_text: str = ""
    help_text: str = ""
    stale: bool = False
    fetched_at_ms: int = 0
    five_hour: Optional[UsageWindow] = None
    weekly: Optional[UsageWindow] = None
    extra_limits: list[UsageWindow] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "shortLabel": self.short_label,
            "plan": self.plan,
            "status": self.status.value,
            "statusText": self.status_text,
            "helpText": self.help_text,
            "stale": self.stale,
            "fetchedAtMs": self.fetched_at_ms,
            "fiveHour": self.five_hour.to_dict() if self.five_hour else None,
            "weekly": self.weekly.to_dict() if self.weekly else None,
            "extraLimits": [w.to_dict() for w in self.extra_limits],
        }

    @classmethod
    def from_cache_dict(cls, spec: "ProviderSpec", raw: Any) -> Optional["ProviderUsage"]:
        if not isinstance(raw, dict):
            return None
        fetched_at = raw.get("fetchedAtMs")
        if not isinstance(fetched_at, int) or fetched_at <= 0:
            return None
        try:
            status = ProviderStatus(raw.get("status", ProviderStatus.OK.value))
        except ValueError:
            status = ProviderStatus.OK
        extra_raw = raw.get("extraLimits")
        extra_limits: list[UsageWindow] = []
        if isinstance(extra_raw, list):
            for item in extra_raw:
                parsed = UsageWindow.from_dict(item)
                if parsed is not None:
                    extra_limits.append(parsed)
        plan = raw.get("plan")
        status_text = raw.get("statusText")
        help_text = raw.get("helpText")
        return cls(
            id=spec.id,
            name=spec.name,
            short_label=spec.short_label,
            plan=plan if isinstance(plan, str) else "",
            status=status,
            status_text=status_text if isinstance(status_text, str) else "",
            help_text=help_text if isinstance(help_text, str) else "",
            stale=bool(raw.get("stale", False)),
            fetched_at_ms=fetched_at,
            five_hour=UsageWindow.from_dict(raw.get("fiveHour")),
            weekly=UsageWindow.from_dict(raw.get("weekly")),
            extra_limits=extra_limits,
        )


@dataclass(frozen=True)
class ProviderSpec:
    id: str
    name: str
    short_label: str
    detect_fn: Callable[[], bool]
    fetch_fn: Callable[[Optional[ProviderUsage], int], Optional[ProviderUsage]]


def now_utc_ms() -> int:
    return int(time.time() * 1000)


def format_iso_utc(ms: int) -> str:
    dt = datetime.fromtimestamp(ms / 1000.0, tz=timezone.utc).replace(microsecond=0)
    return dt.isoformat()


def clamp_percent(value: float) -> float:
    return round(max(0.0, min(100.0, value)), 1)


def normalize_iso_timestamp(raw: Any) -> str:
    if not isinstance(raw, str) or not raw.strip():
        return ""
    text = raw.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat()


def unix_seconds_to_iso_utc(raw: Any) -> str:
    if not isinstance(raw, (int, float)) or raw <= 0:
        return ""
    dt = datetime.fromtimestamp(float(raw), tz=timezone.utc).replace(microsecond=0)
    return dt.isoformat()


def parse_iso_to_ms(iso_str: str) -> Optional[int]:
    if not iso_str:
        return None
    text = iso_str.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp() * 1000)


def apply_elapsed_reset_window(window: Optional[UsageWindow], now_ms: int) -> Optional[UsageWindow]:
    if window is None or not window.resets_at:
        return window
    reset_ms = parse_iso_to_ms(window.resets_at)
    if reset_ms is not None and reset_ms <= now_ms:
        return UsageWindow(label=window.label, used_percent=0.0, resets_at=window.resets_at)
    return window


def apply_elapsed_resets(usage: ProviderUsage, now_ms: int) -> ProviderUsage:
    return ProviderUsage(
        id=usage.id,
        name=usage.name,
        short_label=usage.short_label,
        plan=usage.plan,
        status=usage.status,
        status_text=usage.status_text,
        help_text=usage.help_text,
        stale=usage.stale,
        fetched_at_ms=usage.fetched_at_ms,
        five_hour=apply_elapsed_reset_window(usage.five_hour, now_ms),
        weekly=apply_elapsed_reset_window(usage.weekly, now_ms),
        extra_limits=[
            w for w in (apply_elapsed_reset_window(item, now_ms) for item in usage.extra_limits) if w is not None
        ],
    )


def with_cached_fallback(
    spec: ProviderSpec,
    cached: Optional[ProviderUsage],
    now_ms: int,
    *,
    status: ProviderStatus,
    status_text: str,
    help_text: str,
    stale: bool,
    plan: str = "",
) -> ProviderUsage:
    if cached is not None:
        normalized = apply_elapsed_resets(cached, now_ms)
        return ProviderUsage(
            id=spec.id,
            name=spec.name,
            short_label=spec.short_label,
            plan=plan or normalized.plan,
            status=status,
            status_text=status_text,
            help_text=help_text,
            stale=stale,
            fetched_at_ms=normalized.fetched_at_ms,
            five_hour=normalized.five_hour,
            weekly=normalized.weekly,
            extra_limits=normalized.extra_limits,
        )
    return ProviderUsage(
        id=spec.id,
        name=spec.name,
        short_label=spec.short_label,
        plan=plan,
        status=status,
        status_text=status_text,
        help_text=help_text,
        stale=False,
        fetched_at_ms=now_ms,
    )


def find_binary(name: str) -> Optional[str]:
    env_path = os.environ.get("PATH", "")
    local_bin = os.path.expanduser("~/.local/bin")
    parts = [p for p in env_path.split(os.pathsep) if p]
    if local_bin not in parts:
        parts.append(local_bin)
    return shutil.which(name, path=os.pathsep.join(parts))


def get_cache_dir() -> str:
    xdg = os.environ.get("XDG_CACHE_HOME", "").strip()
    base = os.path.expanduser(xdg) if xdg else os.path.expanduser("~/.cache")
    return os.path.join(base, "com.juanix.aiusage")


def read_cache(spec: ProviderSpec) -> Optional[ProviderUsage]:
    path = os.path.join(get_cache_dir(), f"{spec.id}.json")
    try:
        with open(path, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
    except (OSError, json.JSONDecodeError):
        return None
    return ProviderUsage.from_cache_dict(spec, raw)


def write_cache(usage: ProviderUsage) -> None:
    cache_dir = get_cache_dir()
    os.makedirs(cache_dir, mode=0o700, exist_ok=True)
    target = os.path.join(cache_dir, f"{usage.id}.json")
    payload = json.dumps(usage.to_dict(), separators=(",", ":"))
    fd, tmp_path = tempfile.mkstemp(prefix=f".{usage.id}.", suffix=".tmp", dir=cache_dir)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
            fh.flush()
        os.replace(tmp_path, target)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def _read_json_file(path: str) -> Optional[dict[str, Any]]:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _to_int(value: Any, default: int = 0) -> int:
    if isinstance(value, bool):
        return default
    if isinstance(value, (int, float)):
        return int(value)
    return default


# --- Claude provider ---


def _claude_config_dir() -> str:
    override = os.environ.get("CLAUDE_CONFIG_DIR", "").strip()
    return os.path.expanduser(override) if override else os.path.expanduser("~/.claude")


def _claude_credentials_path() -> str:
    return os.path.join(_claude_config_dir(), ".credentials.json")


def _claude_state_path() -> str:
    return os.path.expanduser("~/.claude.json")


def format_claude_plan(subscription_type: str, rate_limit_tier: str) -> str:
    sub = subscription_type.strip().lower()
    tier = rate_limit_tier.strip().lower()
    base = CLAUDE_SUBSCRIPTION_NAMES.get(sub, "")
    if not base and sub:
        base = sub.replace("_", " ").title()
    if not base and tier:
        for key, label in CLAUDE_SUBSCRIPTION_NAMES.items():
            if re.search(rf"(?:^|_){re.escape(key)}(?:_|$)", tier):
                base = label
                break
    mult_match = re.search(r"(?:^|_)(\d+x)(?:_|$)", tier)
    multiplier = mult_match.group(1) if mult_match else ""
    if base and multiplier and multiplier not in base.lower():
        return f"{base} {multiplier}"
    return base or multiplier


def parse_claude_usage_payload(data: dict[str, Any]) -> tuple[Optional[UsageWindow], Optional[UsageWindow], list[UsageWindow]]:
    five_hour: Optional[UsageWindow] = None
    weekly: Optional[UsageWindow] = None
    extra_limits: list[UsageWindow] = []

    raw_5h = data.get("five_hour")
    if isinstance(raw_5h, dict) and isinstance(raw_5h.get("utilization"), (int, float)):
        five_hour = UsageWindow(
            label="5-hour",
            used_percent=clamp_percent(float(raw_5h["utilization"])),
            resets_at=normalize_iso_timestamp(raw_5h.get("resets_at")),
        )

    raw_7d = data.get("seven_day")
    if isinstance(raw_7d, dict) and isinstance(raw_7d.get("utilization"), (int, float)):
        weekly = UsageWindow(
            label="Weekly",
            used_percent=clamp_percent(float(raw_7d["utilization"])),
            resets_at=normalize_iso_timestamp(raw_7d.get("resets_at")),
        )

    raw_limits = data.get("limits")
    if isinstance(raw_limits, list):
        for item in raw_limits:
            if not isinstance(item, dict):
                continue
            scope = item.get("scope")
            if not isinstance(scope, dict):
                continue
            model = scope.get("model")
            surface = scope.get("surface")
            scope_name = ""
            if isinstance(model, dict):
                scope_name = str(model.get("display_name") or model.get("id") or "").strip()
            if not scope_name and isinstance(surface, dict):
                scope_name = str(surface.get("display_name") or surface.get("id") or "").strip()
            elif not scope_name and isinstance(surface, str):
                scope_name = surface.strip()
            if not scope_name:
                continue

            pct = item.get("percent")
            if not isinstance(pct, (int, float)):
                pct = item.get("utilization")
            if not isinstance(pct, (int, float)):
                continue

            group = str(item.get("group") or "").strip().lower()
            suffix = "5h" if group == "session" else "Weekly" if group == "weekly" else ""
            label = f"{scope_name} {suffix}".strip()
            extra_limits.append(
                UsageWindow(
                    label=label,
                    used_percent=clamp_percent(float(pct)),
                    resets_at=normalize_iso_timestamp(item.get("resets_at")),
                )
            )

    return five_hour, weekly, extra_limits


def detect_claude() -> bool:
    return os.path.isfile(_claude_credentials_path())


def fetch_claude(cached: Optional[ProviderUsage], now_ms: int) -> Optional[ProviderUsage]:
    spec = PROVIDERS_BY_ID["claude"]
    creds = _read_json_file(_claude_credentials_path())
    oauth = creds.get("claudeAiOauth") if isinstance(creds, dict) else None
    if not isinstance(oauth, dict):
        return with_cached_fallback(
            spec,
            cached,
            now_ms,
            status=ProviderStatus.AUTH_EXPIRED,
            status_text="Sign-in expired",
            help_text="Run claude auth login to sign in again.",
            stale=cached is not None,
        )

    access_token = oauth.get("accessToken")
    expires_at = _to_int(oauth.get("expiresAt"))
    refresh_expires_at = _to_int(oauth.get("refreshTokenExpiresAt"))
    subscription_type = str(oauth.get("subscriptionType") or "")
    rate_limit_tier = str(oauth.get("rateLimitTier") or "")

    state = _read_json_file(_claude_state_path())
    if isinstance(state, dict):
        account = state.get("oauthAccount")
        if isinstance(account, dict):
            override_tier = account.get("userRateLimitTier") or account.get("organizationRateLimitTier")
            if isinstance(override_tier, str) and override_tier.strip():
                rate_limit_tier = override_tier.strip()

    plan = format_claude_plan(subscription_type, rate_limit_tier)

    if expires_at > 0 and expires_at <= now_ms:
        if refresh_expires_at > now_ms:
            return with_cached_fallback(
                spec,
                cached,
                now_ms,
                status=ProviderStatus.LIMITS_PAUSED,
                status_text="Limits paused",
                help_text="Start Claude Code to refresh its access token.",
                stale=cached is not None,
                plan=plan,
            )
        return with_cached_fallback(
            spec,
            cached,
            now_ms,
            status=ProviderStatus.AUTH_EXPIRED,
            status_text="Sign-in expired",
            help_text="Run claude auth login to sign in again.",
            stale=cached is not None,
            plan=plan,
        )

    if not isinstance(access_token, str) or not access_token.strip():
        return with_cached_fallback(
            spec,
            cached,
            now_ms,
            status=ProviderStatus.AUTH_EXPIRED,
            status_text="Sign-in expired",
            help_text="Run claude auth login to sign in again.",
            stale=cached is not None,
            plan=plan,
        )

    req = urllib.request.Request(
        CLAUDE_USAGE_URL,
        headers={
            "Authorization": f"Bearer {access_token.strip()}",
            "anthropic-beta": CLAUDE_BETA_HEADER,
            "Accept": "application/json",
            "User-Agent": "ai-usage-plasmoid/1",
        },
        method="GET",
    )

    try:
        with urllib.request.urlopen(req, timeout=CLAUDE_HTTP_TIMEOUT) as resp:
            body = resp.read().decode("utf-8", errors="replace")
        payload = json.loads(body)
        if not isinstance(payload, dict):
            raise ValueError("unexpected response format")
    except urllib.error.HTTPError as exc:
        code = exc.code
        exc.close()
        if code == 429:
            if cached is not None:
                age_sec = max(0.0, (now_ms - cached.fetched_at_ms) / 1000.0)
                if age_sec < CLAUDE_429_FRESH_SECONDS:
                    return with_cached_fallback(
                        spec,
                        cached,
                        now_ms,
                        status=ProviderStatus.OK,
                        status_text="",
                        help_text="",
                        stale=False,
                        plan=plan,
                    )
                return with_cached_fallback(
                    spec,
                    cached,
                    now_ms,
                    status=ProviderStatus.STALE,
                    status_text="Rate limited",
                    help_text="Showing cached usage.",
                    stale=True,
                    plan=plan,
                )
            return ProviderUsage(
                id=spec.id,
                name=spec.name,
                short_label=spec.short_label,
                plan=plan,
                status=ProviderStatus.ERROR,
                status_text="Rate limited",
                help_text="Anthropic usage API rate limited.",
                stale=False,
                fetched_at_ms=now_ms,
            )
        if code in (401, 403):
            return with_cached_fallback(
                spec,
                cached,
                now_ms,
                status=ProviderStatus.AUTH_EXPIRED,
                status_text="Sign-in expired",
                help_text="Run claude auth login to sign in again.",
                stale=cached is not None,
                plan=plan,
            )
        return with_cached_fallback(
            spec,
            cached,
            now_ms,
            status=ProviderStatus.STALE if cached is not None else ProviderStatus.ERROR,
            status_text=f"HTTP {code}",
            help_text="Showing cached usage." if cached is not None else f"Claude usage request failed (HTTP {code}).",
            stale=cached is not None,
            plan=plan,
        )
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError, ValueError):
        return with_cached_fallback(
            spec,
            cached,
            now_ms,
            status=ProviderStatus.STALE if cached is not None else ProviderStatus.ERROR,
            status_text="Offline" if cached is not None else "Unavailable",
            help_text="Showing cached usage." if cached is not None else "Could not reach Claude usage API.",
            stale=cached is not None,
            plan=plan,
        )

    five_hour, weekly, extra_limits = parse_claude_usage_payload(payload)
    return apply_elapsed_resets(
        ProviderUsage(
            id=spec.id,
            name=spec.name,
            short_label=spec.short_label,
            plan=plan,
            status=ProviderStatus.OK,
            status_text="",
            help_text="",
            stale=False,
            fetched_at_ms=now_ms,
            five_hour=five_hour,
            weekly=weekly,
            extra_limits=extra_limits,
        ),
        now_ms,
    )


# --- Codex provider ---


def _codex_home() -> str:
    override = os.environ.get("CODEX_HOME", "").strip()
    return os.path.expanduser(override) if override else os.path.expanduser("~/.codex")


def _codex_has_non_file_credentials_store(config_path: str) -> bool:
    try:
        with open(config_path, "r", encoding="utf-8") as fh:
            text = fh.read()
    except OSError:
        return False
    match = re.search(r'^\s*cli_auth_credentials_store\s*=\s*"([^"]+)"', text, flags=re.MULTILINE)
    if not match:
        return False
    return match.group(1).strip().lower() != "file"


def detect_codex() -> bool:
    if find_binary("codex") is None:
        return False
    home = _codex_home()
    auth_path = os.path.join(home, "auth.json")
    config_path = os.path.join(home, "config.toml")

    if os.path.isfile(auth_path):
        auth_data = _read_json_file(auth_path)
        if isinstance(auth_data, dict):
            auth_mode = auth_data.get("auth_mode")
            if auth_mode == "apikey":
                return False
            if auth_mode is None and not auth_data.get("tokens") and (
                auth_data.get("OPENAI_API_KEY") or os.environ.get("OPENAI_API_KEY")
            ):
                return False
        return True

    if os.environ.get("CODEX_ACCESS_TOKEN", "").strip():
        return True

    return _codex_has_non_file_credentials_store(config_path)


def format_codex_plan(plan_type: Any) -> str:
    if not isinstance(plan_type, str) or not plan_type.strip():
        return ""
    key = plan_type.strip().lower()
    if key in CODEX_PLAN_NAMES:
        return CODEX_PLAN_NAMES[key]
    return plan_type.strip().replace("_", " ").title()


def _parse_codex_window(raw: Any, default_label: str) -> tuple[Optional[UsageWindow], Optional[int]]:
    if not isinstance(raw, dict):
        return None, None
    used = raw.get("usedPercent")
    if not isinstance(used, (int, float)):
        return None, None
    mins = raw.get("windowDurationMins")
    duration_mins = int(mins) if isinstance(mins, (int, float)) and mins > 0 else None
    resets_at = unix_seconds_to_iso_utc(raw.get("resetsAt"))
    return UsageWindow(label=default_label, used_percent=clamp_percent(float(used)), resets_at=resets_at), duration_mins


def parse_codex_rate_limits(
    result: dict[str, Any],
) -> tuple[str, Optional[UsageWindow], Optional[UsageWindow], list[UsageWindow]]:
    by_id = result.get("rateLimitsByLimitId")
    general_key: Optional[str] = None
    general_bucket: Optional[dict[str, Any]] = None

    if isinstance(by_id, dict) and by_id:
        if isinstance(by_id.get("codex"), dict):
            general_key = "codex"
            general_bucket = by_id["codex"]
        else:
            for k, v in by_id.items():
                if isinstance(v, dict):
                    general_key = k
                    general_bucket = v
                    break

    if general_bucket is None and isinstance(result.get("rateLimits"), dict):
        general_bucket = result["rateLimits"]

    if general_bucket is None:
        return "", None, None, []

    plan = format_codex_plan(general_bucket.get("planType"))
    five_hour: Optional[UsageWindow] = None
    weekly: Optional[UsageWindow] = None

    for slot_key, default_is_weekly in (("primary", False), ("secondary", True)):
        win, mins = _parse_codex_window(general_bucket.get(slot_key), "Weekly" if default_is_weekly else "5-hour")
        if win is None:
            continue
        is_weekly = (mins >= 1440) if mins is not None else default_is_weekly
        if is_weekly:
            weekly = UsageWindow(label="Weekly", used_percent=win.used_percent, resets_at=win.resets_at)
        else:
            five_hour = UsageWindow(label="5-hour", used_percent=win.used_percent, resets_at=win.resets_at)

    extra_limits: list[UsageWindow] = []
    if isinstance(by_id, dict):
        for key, bucket in by_id.items():
            if key == general_key or not isinstance(bucket, dict):
                continue
            base_name = str(bucket.get("limitName") or key).strip()
            for slot_key, default_is_weekly in (("primary", False), ("secondary", True)):
                win, mins = _parse_codex_window(bucket.get(slot_key), "")
                if win is None:
                    continue
                is_weekly = (mins >= 1440) if mins is not None else default_is_weekly
                suffix = "Weekly" if is_weekly else "5h"
                extra_limits.append(
                    UsageWindow(
                        label=f"{base_name} {suffix}",
                        used_percent=win.used_percent,
                        resets_at=win.resets_at,
                    )
                )

    return plan, five_hour, weekly, extra_limits


def _probe_codex_rate_limits(codex_bin: str) -> dict[str, Any]:
    with tempfile.TemporaryFile() as stderr_f:
        proc = subprocess.Popen(
            [codex_bin, "-s", "read-only", "-a", "on-request", "app-server"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=stderr_f,
        )
        assert proc.stdin is not None and proc.stdout is not None
        fd = proc.stdout.fileno()
        buf = bytearray()

        def read_response(target_id: int, timeout: float) -> dict[str, Any]:
            deadline = time.monotonic() + timeout
            while True:
                while True:
                    nl = buf.find(b"\n")
                    if nl == -1:
                        break
                    line = bytes(buf[:nl])
                    del buf[: nl + 1]
                    if not line.strip():
                        continue
                    try:
                        msg = json.loads(line.decode("utf-8", errors="replace"))
                    except json.JSONDecodeError:
                        continue
                    if isinstance(msg, dict) and msg.get("id") == target_id:
                        return msg
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError(f"codex rpc timed out waiting for id {target_id}")
                readable, _, _ = select.select([fd], [], [], remaining)
                if not readable:
                    raise TimeoutError(f"codex rpc timed out waiting for id {target_id}")
                chunk = os.read(fd, 65536)
                if not chunk:
                    raise EOFError("codex app-server closed stdout")
                buf.extend(chunk)

        try:
            init_req = json.dumps(
                {
                    "id": 1,
                    "method": "initialize",
                    "params": {"clientInfo": {"name": "ai-usage-plasmoid", "version": "1"}},
                }
            )
            proc.stdin.write((init_req + "\n").encode("utf-8"))
            proc.stdin.flush()
            read_response(1, CODEX_RPC_TIMEOUT)

            initialized_notif = json.dumps({"method": "initialized", "params": {}})
            proc.stdin.write((initialized_notif + "\n").encode("utf-8"))
            proc.stdin.flush()

            limits_req = json.dumps({"id": 2, "method": "account/rateLimits/read", "params": {}})
            proc.stdin.write((limits_req + "\n").encode("utf-8"))
            proc.stdin.flush()
            return read_response(2, CODEX_RPC_TIMEOUT)
        finally:
            try:
                proc.stdin.close()
            except OSError:
                pass
            try:
                proc.stdout.close()
            except OSError:
                pass
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=2)


def fetch_codex(cached: Optional[ProviderUsage], now_ms: int) -> Optional[ProviderUsage]:
    spec = PROVIDERS_BY_ID["codex"]
    codex_bin = find_binary("codex")
    if codex_bin is None:
        return None

    try:
        resp = _probe_codex_rate_limits(codex_bin)
    except (OSError, TimeoutError, EOFError, ValueError):
        return with_cached_fallback(
            spec,
            cached,
            now_ms,
            status=ProviderStatus.STALE if cached is not None else ProviderStatus.ERROR,
            status_text="Unavailable",
            help_text="Showing cached usage." if cached is not None else "Could not query Codex app-server.",
            stale=cached is not None,
        )

    if "error" in resp and resp["error"]:
        err = resp["error"]
        msg = str(err.get("message", "") if isinstance(err, dict) else err).lower()
        if any(token in msg for token in ("auth", "login", "unauthorized", "401", "sign in")):
            return with_cached_fallback(
                spec,
                cached,
                now_ms,
                status=ProviderStatus.AUTH_EXPIRED,
                status_text="Sign-in expired",
                help_text="Run codex login to sign in again.",
                stale=cached is not None,
            )
        return with_cached_fallback(
            spec,
            cached,
            now_ms,
            status=ProviderStatus.STALE if cached is not None else ProviderStatus.ERROR,
            status_text="Unavailable",
            help_text="Showing cached usage." if cached is not None else "Codex rate limit query failed.",
            stale=cached is not None,
        )

    result = resp.get("result")
    if not isinstance(result, dict):
        return with_cached_fallback(
            spec,
            cached,
            now_ms,
            status=ProviderStatus.STALE if cached is not None else ProviderStatus.ERROR,
            status_text="Unavailable",
            help_text="Showing cached usage." if cached is not None else "Unexpected Codex response.",
            stale=cached is not None,
        )

    plan, five_hour, weekly, extra_limits = parse_codex_rate_limits(result)
    return apply_elapsed_resets(
        ProviderUsage(
            id=spec.id,
            name=spec.name,
            short_label=spec.short_label,
            plan=plan,
            status=ProviderStatus.OK,
            status_text="",
            help_text="",
            stale=False,
            fetched_at_ms=now_ms,
            five_hour=five_hour,
            weekly=weekly,
            extra_limits=extra_limits,
        ),
        now_ms,
    )


# --- AGY provider ---


def _agy_token_paths() -> tuple[str, str]:
    return (
        os.path.expanduser("~/.gemini/antigravity-cli/antigravity-oauth-token"),
        os.path.expanduser("~/.gemini/antigravity-acp/antigravity-oauth-token"),
    )


def detect_agy() -> bool:
    if find_binary("agy") is None:
        return False
    return any(os.path.isfile(p) for p in _agy_token_paths())


def _shorten_agy_group_name(name: str) -> str:
    cleaned = name.strip()
    lower = cleaned.lower()
    if "claude" in lower and "gpt" in lower:
        return "Claude/GPT"
    cleaned = re.sub(r"\s+models$", "", cleaned, flags=re.IGNORECASE).strip()
    return cleaned or "Other"


def parse_agy_usage_payload(
    payload: dict[str, Any],
) -> tuple[str, Optional[UsageWindow], Optional[UsageWindow], list[UsageWindow]]:
    command = payload.get("command")
    data = command.get("data") if isinstance(command, dict) else None
    groups = data.get("groups") if isinstance(data, dict) else None
    if not isinstance(groups, list) or not groups:
        return "", None, None, []

    primary_idx = 0
    for idx, group in enumerate(groups):
        if isinstance(group, dict) and str(group.get("name") or "").strip().lower() == "gemini models":
            primary_idx = idx
            break

    primary_group = groups[primary_idx] if isinstance(groups[primary_idx], dict) else {}
    five_hour: Optional[UsageWindow] = None
    weekly: Optional[UsageWindow] = None

    for bucket in primary_group.get("buckets") or []:
        if not isinstance(bucket, dict):
            continue
        rem = bucket.get("remaining_fraction")
        if not isinstance(rem, (int, float)):
            continue
        used = clamp_percent((1.0 - float(rem)) * 100.0)
        resets_at = normalize_iso_timestamp(bucket.get("reset_time"))
        window = str(bucket.get("window") or "").strip().lower()
        if window == "5h":
            five_hour = UsageWindow(label="5-hour", used_percent=used, resets_at=resets_at)
        elif window == "weekly":
            weekly = UsageWindow(label="Weekly", used_percent=used, resets_at=resets_at)

    extra_limits: list[UsageWindow] = []
    window_order = {"5h": 0, "weekly": 1}
    for idx, group in enumerate(groups):
        if idx == primary_idx or not isinstance(group, dict):
            continue
        short_group = _shorten_agy_group_name(str(group.get("name") or ""))
        buckets = [b for b in (group.get("buckets") or []) if isinstance(b, dict)]
        buckets.sort(key=lambda b: window_order.get(str(b.get("window") or "").strip().lower(), 99))
        for bucket in buckets:
            rem = bucket.get("remaining_fraction")
            if not isinstance(rem, (int, float)):
                continue
            used = clamp_percent((1.0 - float(rem)) * 100.0)
            resets_at = normalize_iso_timestamp(bucket.get("reset_time"))
            window = str(bucket.get("window") or "").strip().lower()
            suffix = "5h" if window == "5h" else "Weekly" if window == "weekly" else window
            label = f"{short_group} {suffix}".strip()
            extra_limits.append(UsageWindow(label=label, used_percent=used, resets_at=resets_at))

    plan = "Gemini" if (five_hour is not None or weekly is not None) else ""
    return plan, five_hour, weekly, extra_limits


def fetch_agy(cached: Optional[ProviderUsage], now_ms: int) -> Optional[ProviderUsage]:
    spec = PROVIDERS_BY_ID["agy"]
    agy_bin = find_binary("agy")
    if agy_bin is None:
        return None

    try:
        proc = subprocess.run(
            [agy_bin, "usage", "--json"],
            capture_output=True,
            text=True,
            timeout=AGY_CMD_TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return with_cached_fallback(
            spec,
            cached,
            now_ms,
            status=ProviderStatus.STALE if cached is not None else ProviderStatus.ERROR,
            status_text="Unavailable",
            help_text="Showing cached usage." if cached is not None else "Could not run agy usage.",
            stale=cached is not None,
        )

    if proc.returncode != 0:
        combined = f"{proc.stderr} {proc.stdout}".lower()
        if any(tok in combined for tok in ("401", "unauthorized", "not logged in", "login", "auth")):
            return with_cached_fallback(
                spec,
                cached,
                now_ms,
                status=ProviderStatus.AUTH_EXPIRED,
                status_text="Sign-in expired",
                help_text="Run agy auth login to sign in again.",
                stale=cached is not None,
            )
        return with_cached_fallback(
            spec,
            cached,
            now_ms,
            status=ProviderStatus.STALE if cached is not None else ProviderStatus.ERROR,
            status_text="Unavailable",
            help_text="Showing cached usage." if cached is not None else "agy usage command failed.",
            stale=cached is not None,
        )

    try:
        payload = json.loads(proc.stdout)
        if not isinstance(payload, dict):
            raise ValueError("unexpected agy json")
    except (json.JSONDecodeError, ValueError):
        return with_cached_fallback(
            spec,
            cached,
            now_ms,
            status=ProviderStatus.STALE if cached is not None else ProviderStatus.ERROR,
            status_text="Unavailable",
            help_text="Showing cached usage." if cached is not None else "Invalid agy usage output.",
            stale=cached is not None,
        )

    plan, five_hour, weekly, extra_limits = parse_agy_usage_payload(payload)
    return apply_elapsed_resets(
        ProviderUsage(
            id=spec.id,
            name=spec.name,
            short_label=spec.short_label,
            plan=plan,
            status=ProviderStatus.OK,
            status_text="",
            help_text="",
            stale=False,
            fetched_at_ms=now_ms,
            five_hour=five_hour,
            weekly=weekly,
            extra_limits=extra_limits,
        ),
        now_ms,
    )


# --- OpenCode Go provider ---


def _opencode_data_dir() -> str:
    xdg = os.environ.get("XDG_DATA_HOME", "").strip()
    base = os.path.expanduser(xdg) if xdg else os.path.expanduser("~/.local/share")
    return os.path.join(base, "opencode")


def _opencode_config_dir() -> str:
    override = os.environ.get("OPENCODE_CONFIG_DIR", "").strip()
    if override:
        return os.path.expanduser(override)
    xdg = os.environ.get("XDG_CONFIG_HOME", "").strip()
    base = os.path.expanduser(xdg) if xdg else os.path.expanduser("~/.config")
    return os.path.join(base, "opencode")


def _opencode_db_path() -> str:
    override = os.environ.get("OPENCODE_DB", "").strip()
    if override == ":memory:":
        return ""
    if override:
        return override if os.path.isabs(override) else os.path.join(_opencode_data_dir(), override)
    return os.path.join(_opencode_data_dir(), "opencode.db")


def _opencode_auth_json_path() -> str:
    return os.path.join(_opencode_data_dir(), "auth.json")


def _resolve_env_template(value: str) -> str:
    text = value.strip()
    match = re.fullmatch(r"\{env:([A-Za-z_][A-Za-z0-9_]*)\}", text)
    if match:
        return os.environ.get(match.group(1), "").strip()
    return text


def _opencode_config_api_key() -> str:
    paths = [
        os.path.join(_opencode_config_dir(), "opencode.json"),
        os.path.join(_opencode_config_dir(), "opencode.jsonc"),
    ]
    explicit = os.environ.get("OPENCODE_CONFIG", "").strip()
    if explicit:
        paths.append(os.path.expanduser(explicit))
    for path in reversed(paths):
        data = _read_json_file(path)
        if not isinstance(data, dict):
            continue
        for section, settings_key in (("providers", "settings"), ("provider", "options")):
            section_data = data.get(section)
            if not isinstance(section_data, dict):
                continue
            for provider_key in ("opencode-go", "opencode"):
                entry = section_data.get(provider_key)
                if not isinstance(entry, dict):
                    continue
                settings = entry.get(settings_key)
                if not isinstance(settings, dict):
                    continue
                raw = settings.get("apiKey")
                if isinstance(raw, str) and raw.strip():
                    key = _resolve_env_template(raw)
                    if key:
                        return key
    return ""


def _read_opencode_db_rows(sql: str, params: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
    db_path = _opencode_db_path()
    if not db_path or not os.path.isfile(db_path):
        return []
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=1.0)
    except sqlite3.Error:
        return []
    try:
        return conn.execute(sql, params).fetchall()
    except sqlite3.Error:
        return []
    finally:
        conn.close()


def _read_opencode_api_key_from_db() -> str:
    rows = _read_opencode_db_rows(
        "SELECT value FROM credential WHERE integration_id IN ('opencode-go', 'opencode') "
        "ORDER BY CASE integration_id WHEN 'opencode-go' THEN 0 ELSE 1 END, "
        "CAST(COALESCE(active, 0) AS INTEGER) DESC, time_updated DESC"
    )
    for (raw,) in rows:
        try:
            value = json.loads(raw) if isinstance(raw, str) else raw
        except json.JSONDecodeError:
            continue
        if not isinstance(value, dict):
            continue
        kind = str(value.get("type") or "").strip().lower()
        key = value.get("key")
        if kind in ("api", "key") and isinstance(key, str) and key.strip():
            return key.strip()
    return ""


def _read_opencode_console_credential() -> Optional[dict[str, Any]]:
    rows = _read_opencode_db_rows(
        "SELECT value FROM credential WHERE integration_id = 'opencode' AND active = 1 "
        "ORDER BY time_updated DESC LIMIT 1"
    )
    if not rows:
        rows = _read_opencode_db_rows(
            "SELECT value FROM credential WHERE integration_id = 'opencode' "
            "ORDER BY CAST(COALESCE(active, 0) AS INTEGER) DESC, time_updated DESC LIMIT 1"
        )
    for (raw,) in rows:
        try:
            value = json.loads(raw) if isinstance(raw, str) else raw
        except json.JSONDecodeError:
            continue
        if not isinstance(value, dict):
            continue
        if str(value.get("type") or "").strip().lower() != "oauth":
            continue
        access = value.get("access")
        if not isinstance(access, str) or not access.strip():
            continue
        metadata = value.get("metadata") if isinstance(value.get("metadata"), dict) else {}
        server = metadata.get("server")
        org_id = metadata.get("orgID")
        return {
            "access_token": access.strip(),
            "expires_at": _to_int(value.get("expires")),
            "server": server.strip() if isinstance(server, str) and server.strip() else "https://opencode.ai/console",
            "org_id": org_id.strip() if isinstance(org_id, str) and org_id.strip() else "",
        }
    return None


def _resolve_opencode_go_api_key() -> str:
    env_key = os.environ.get("OPENCODE_API_KEY", "").strip()
    if env_key:
        return env_key
    config_key = _opencode_config_api_key()
    if config_key:
        return config_key
    db_key = _read_opencode_api_key_from_db()
    if db_key:
        return db_key
    raw_auth = _read_json_file(_opencode_auth_json_path())
    if isinstance(raw_auth, dict):
        for provider_key in ("opencode-go", "opencode"):
            entry = raw_auth.get(provider_key)
            if not isinstance(entry, dict):
                continue
            kind = str(entry.get("type") or "").strip().lower()
            key = entry.get("key")
            if kind in ("api", "key") and isinstance(key, str) and key.strip():
                return key.strip()
    return ""


def detect_opencode_go() -> bool:
    return _read_opencode_console_credential() is not None or bool(_resolve_opencode_go_api_key())


def _to_number(value: Any) -> Optional[float]:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.strip())
        except ValueError:
            return None
    return None


def _opencode_go_not_subscribed(status: int, text: str, *, console: bool) -> bool:
    if console and status == 404:
        return True
    if status != 403:
        return False
    try:
        payload = json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return False
    if not isinstance(payload, dict) or payload.get("type") != "error":
        return False
    error = payload.get("error")
    return isinstance(error, dict) and error.get("type") == "EntitlementError"


def _parse_opencode_go_console_meter(raw: Any, label: str, fallback_resets: Any) -> Optional[UsageWindow]:
    if not isinstance(raw, dict):
        return None
    limit = _to_number(raw.get("limitMicroCents"))
    used = _to_number(raw.get("usedMicroCents"))
    if limit is None or used is None or limit < 0 or used < 0:
        return None
    if limit == 0:
        percent = 100.0 if used > 0 else 0.0
    else:
        percent = (used / limit) * 100.0
    resets_at = normalize_iso_timestamp(raw.get("resetsAt")) or normalize_iso_timestamp(fallback_resets)
    return UsageWindow(label=label, used_percent=clamp_percent(percent), resets_at=resets_at)


def parse_opencode_go_console_payload(
    payload: dict[str, Any],
) -> tuple[str, Optional[UsageWindow], Optional[UsageWindow], list[UsageWindow]]:
    access = payload.get("access")
    meters = access.get("meters") if isinstance(access, dict) else None
    if not isinstance(meters, dict):
        return "", None, None, []
    fallback_resets = access.get("endsAt")
    five_hour = _parse_opencode_go_console_meter(meters.get("fiveHour"), "5-hour", fallback_resets)
    weekly = _parse_opencode_go_console_meter(meters.get("week"), "Weekly", fallback_resets)
    monthly = _parse_opencode_go_console_meter(meters.get("month"), "Monthly", fallback_resets)
    extra_limits = [monthly] if monthly is not None else []
    product = payload.get("product")
    plan = "Go" if not isinstance(product, str) or product.strip().lower() == "go" else product.strip().title()
    return plan, five_hour, weekly, extra_limits


def parse_opencode_go_usage_payload(
    payload: dict[str, Any],
) -> tuple[Optional[UsageWindow], Optional[UsageWindow], list[UsageWindow]]:
    usage = payload.get("usage")
    if not isinstance(usage, dict):
        return None, None, []
    five_hour: Optional[UsageWindow] = None
    weekly: Optional[UsageWindow] = None
    extra_limits: list[UsageWindow] = []
    for key, label in (("rolling", "5-hour"), ("weekly", "Weekly"), ("monthly", "Monthly")):
        item = usage.get(key)
        if not isinstance(item, dict):
            continue
        status = str(item.get("status") or "").strip().lower()
        percent = _to_number(item.get("percent"))
        if status not in ("ok", "rate-limited") or percent is None:
            continue
        used_percent = 100.0 if status == "rate-limited" else clamp_percent(percent)
        window = UsageWindow(
            label=label,
            used_percent=clamp_percent(used_percent),
            resets_at=normalize_iso_timestamp(item.get("resetsAt")),
        )
        if key == "rolling":
            five_hour = window
        elif key == "weekly":
            weekly = window
        else:
            extra_limits.append(window)
    return five_hour, weekly, extra_limits


def _opencode_go_request_json(url: str, headers: dict[str, str]) -> tuple[int, Optional[dict[str, Any]], str]:
    req_headers = {
        "Accept": "application/json",
        "User-Agent": "ai-usage-plasmoid/1",
        **headers,
    }
    req = urllib.request.Request(url, headers=req_headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=OPENCODE_HTTP_TIMEOUT) as resp:
            body = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        code = exc.code
        try:
            detail = exc.read().decode("utf-8", errors="replace")[:2000]
        except OSError:
            detail = ""
        exc.close()
        return code, None, detail
    except (urllib.error.URLError, TimeoutError, OSError):
        return 0, None, ""
    try:
        payload = json.loads(body)
    except json.JSONDecodeError:
        return 0, None, ""
    if not isinstance(payload, dict):
        return 0, None, ""
    return 200, payload, ""


def _opencode_go_usage_ok(
    spec: ProviderSpec,
    now_ms: int,
    *,
    plan: str,
    five_hour: Optional[UsageWindow],
    weekly: Optional[UsageWindow],
    extra_limits: list[UsageWindow],
) -> ProviderUsage:
    return apply_elapsed_resets(
        ProviderUsage(
            id=spec.id,
            name=spec.name,
            short_label=spec.short_label,
            plan=plan,
            status=ProviderStatus.OK,
            status_text="",
            help_text="",
            stale=False,
            fetched_at_ms=now_ms,
            five_hour=five_hour,
            weekly=weekly,
            extra_limits=extra_limits,
        ),
        now_ms,
    )


def fetch_opencode_go(cached: Optional[ProviderUsage], now_ms: int) -> Optional[ProviderUsage]:
    spec = PROVIDERS_BY_ID["opencode-go"]
    console_failure: Optional[tuple[str, str]] = None
    console_credential = _read_opencode_console_credential()

    if console_credential is not None:
        expires_at = console_credential["expires_at"]
        if expires_at > 0 and expires_at <= now_ms:
            console_failure = ("Sign-in expired", "Run opencode auth login opencode to sign in again.")
        else:
            headers = {"Authorization": f"Bearer {console_credential['access_token']}"}
            if console_credential["org_id"]:
                headers["x-org-id"] = console_credential["org_id"]
            base_url = console_credential["server"].rstrip("/")
            status_code, payload, error_text = _opencode_go_request_json(base_url + "/api/go/status", headers)
            if status_code == 200 and payload is not None:
                if not isinstance(payload.get("access"), dict):
                    return None
                plan, five_hour, weekly, extra_limits = parse_opencode_go_console_payload(payload)
                if five_hour is not None or weekly is not None or extra_limits:
                    return _opencode_go_usage_ok(
                        spec,
                        now_ms,
                        plan=plan or "Go",
                        five_hour=five_hour,
                        weekly=weekly,
                        extra_limits=extra_limits,
                    )
                console_failure = ("Unavailable", "OpenCode Go returned an unexpected usage response.")
            elif _opencode_go_not_subscribed(status_code, error_text, console=True):
                return None
            elif status_code in (401, 403):
                console_failure = ("Sign-in expired", "Run opencode auth login opencode to sign in again.")
            elif status_code == 429:
                console_failure = ("Rate limited", "OpenCode Go API rate limited.")
            elif status_code > 0:
                console_failure = ("Unavailable", f"OpenCode Go request failed (HTTP {status_code}).")
            else:
                console_failure = ("Unavailable", "Could not reach OpenCode Go API.")

    api_key = _resolve_opencode_go_api_key()
    if api_key:
        status_code, payload, error_text = _opencode_go_request_json(
            OPENCODE_GO_USAGE_URL,
            {"Authorization": f"Bearer {api_key}"},
        )
        if status_code == 200 and payload is not None:
            five_hour, weekly, extra_limits = parse_opencode_go_usage_payload(payload)
            if five_hour is not None or weekly is not None or extra_limits:
                return _opencode_go_usage_ok(
                    spec,
                    now_ms,
                    plan="Go",
                    five_hour=five_hour,
                    weekly=weekly,
                    extra_limits=extra_limits,
                )
            failure = ("Unavailable", "OpenCode Go returned an unexpected usage response.")
        elif _opencode_go_not_subscribed(status_code, error_text, console=False):
            return None
        elif status_code in (401, 403):
            return with_cached_fallback(
                spec,
                cached,
                now_ms,
                status=ProviderStatus.AUTH_EXPIRED,
                status_text="Sign-in expired",
                help_text="Create a new API key in OpenCode Console or run opencode auth login opencode.",
                stale=cached is not None,
                plan="Go",
            )
        elif status_code == 429:
            failure = ("Rate limited", "OpenCode Go API rate limited.")
        elif status_code > 0:
            failure = ("Unavailable", f"OpenCode Go request failed (HTTP {status_code}).")
        else:
            failure = ("Unavailable", "Could not reach OpenCode Go API.")
        status_text, help_text = failure
        return with_cached_fallback(
            spec,
            cached,
            now_ms,
            status=ProviderStatus.STALE if cached is not None else ProviderStatus.ERROR,
            status_text=status_text,
            help_text="Showing cached usage." if cached is not None else help_text,
            stale=cached is not None,
            plan="Go",
        )

    if console_failure is not None:
        status_text, help_text = console_failure
        is_auth = status_text == "Sign-in expired"
        return with_cached_fallback(
            spec,
            cached,
            now_ms,
            status=ProviderStatus.AUTH_EXPIRED if is_auth else (
                ProviderStatus.STALE if cached is not None else ProviderStatus.ERROR
            ),
            status_text=status_text,
            help_text="Showing cached usage." if cached is not None and not is_auth else help_text,
            stale=cached is not None,
            plan="Go",
        )

    return None


# --- Registry & orchestration ---


PROVIDERS: tuple[ProviderSpec, ...] = (
    ProviderSpec("claude", "Claude", "CL", detect_claude, fetch_claude),
    ProviderSpec("codex", "Codex", "CX", detect_codex, fetch_codex),
    ProviderSpec("agy", "AGY", "AG", detect_agy, fetch_agy),
    ProviderSpec("opencode-go", "OpenCode Go", "GO", detect_opencode_go, fetch_opencode_go),
)

PROVIDERS_BY_ID: dict[str, ProviderSpec] = {spec.id: spec for spec in PROVIDERS}


def collect_provider(spec: ProviderSpec, *, force: bool, cache_seconds: int, now_ms: int) -> Optional[ProviderUsage]:
    cached = read_cache(spec)
    if (
        not force
        and cached is not None
        and cached.status == ProviderStatus.OK
        and cache_seconds > 0
        and 0 <= (now_ms - cached.fetched_at_ms) < cache_seconds * 1000
    ):
        return apply_elapsed_resets(cached, now_ms)

    result = spec.fetch_fn(cached, now_ms)
    if result is None:
        return None
    if result.status == ProviderStatus.OK and not result.stale and result.fetched_at_ms == now_ms:
        try:
            write_cache(result)
        except OSError:
            pass
    return result


def collect_all(*, force: bool = False, cache_seconds: int = DEFAULT_CACHE_SECONDS, now_ms: Optional[int] = None) -> dict[str, Any]:
    ts_ms = now_utc_ms() if now_ms is None else now_ms
    detected = [spec for spec in PROVIDERS if spec.detect_fn()]

    results_by_id: dict[str, ProviderUsage] = {}
    if detected:
        with ThreadPoolExecutor(max_workers=4) as executor:
            futures = {
                spec.id: executor.submit(
                    collect_provider,
                    spec,
                    force=force,
                    cache_seconds=cache_seconds,
                    now_ms=ts_ms,
                )
                for spec in detected
            }
            for spec in detected:
                try:
                    usage = futures[spec.id].result()
                except Exception:
                    usage = ProviderUsage(
                        id=spec.id,
                        name=spec.name,
                        short_label=spec.short_label,
                        status=ProviderStatus.ERROR,
                        status_text="Error",
                        help_text="Unexpected collector failure.",
                        stale=False,
                        fetched_at_ms=ts_ms,
                    )
                if usage is not None:
                    results_by_id[spec.id] = usage

    ordered = [results_by_id[spec.id].to_dict() for spec in PROVIDERS if spec.id in results_by_id]
    return {
        "schemaVersion": SCHEMA_VERSION,
        "updatedAt": format_iso_utc(ts_ms),
        "providers": ordered,
    }


def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Collect AI provider usage limits as JSON.")
    parser.add_argument("--force", action="store_true", help="Bypass per-provider cache.")
    parser.add_argument(
        "--cache-seconds",
        type=int,
        default=DEFAULT_CACHE_SECONDS,
        help=f"Cache TTL in seconds (default: {DEFAULT_CACHE_SECONDS}).",
    )
    return parser.parse_args(argv)


def main(argv: Optional[list[str]] = None) -> int:
    args = parse_args(argv)
    payload = collect_all(force=args.force, cache_seconds=max(0, args.cache_seconds))
    sys.stdout.write(json.dumps(payload, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
