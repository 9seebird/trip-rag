"""Opt-in OpenAI backup and an atomic, shared UTC-day token budget.

Keep identical to portal/app/llm/openai_fallback.py in portal-portfolio.
This limits application usage; it cannot establish OpenAI billing eligibility.
No prompts, answers or credentials are persisted in the budget database.
"""
import copy
from contextlib import closing
import json
import os
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener

MODEL = "gpt-5.4-mini-2026-03-17"
API_URL = "https://api.openai.com/v1/chat/completions"


class BackupUnavailable(RuntimeError):
    """No backup request was permitted or the backup did not complete."""


def enabled():
    return os.environ.get("OPENAI_FALLBACK_ENABLED", "0") == "1"


def api_key():
    """Allow one private, bind-mounted key file for both applications."""
    value = os.environ.get("OPENAI_FALLBACK_API_KEY", "").strip()
    if value:
        return value
    filename = os.environ.get("OPENAI_FALLBACK_KEY_FILE", "").strip()
    if not filename or not Path(filename).is_absolute():
        return ""
    try:
        with open(filename, encoding="utf-8") as source:
            value = source.read(4097).strip()
        return value if len(value) <= 4096 else ""
    except (OSError, UnicodeError):
        return ""


class Cooldown:
    def __init__(self):
        self.until = 0.0
        self.lock = threading.Lock()

    def active(self):
        with self.lock:
            return time.monotonic() < self.until

    def quota(self, seconds=60):
        with self.lock:
            self.until = max(self.until, time.monotonic() + seconds)


class Budget:
    def __init__(self, path, cap=2_000_000, clock=None):
        self.path = str(path)
        self.cap = min(int(cap), 2_000_000)
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        if self.cap <= 0:
            raise BackupUnavailable("백업 AI 사용 한도가 설정되지 않았습니다.")

    def _connect(self):
        # Never silently use an independent in-memory or per-app fallback DB.
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        c = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        c.execute("CREATE TABLE IF NOT EXISTS policy(day TEXT PRIMARY KEY, cap INTEGER NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS reservation("
                  "id TEXT PRIMARY KEY, day TEXT NOT NULL, reserved INTEGER NOT NULL, "
                  "charged INTEGER)")
        c.execute("CREATE INDEX IF NOT EXISTS reservation_day ON reservation(day)")
        return c

    def reserve(self, amount):
        if amount <= 0:
            raise BackupUnavailable("백업 AI 요청 크기를 확인하지 못했습니다.")
        day = self.clock().astimezone(timezone.utc).date().isoformat()
        token = uuid.uuid4().hex
        try:
            with closing(self._connect()) as c:
                c.execute("BEGIN IMMEDIATE")
                c.execute("INSERT INTO policy VALUES(?,?) ON CONFLICT(day) DO UPDATE "
                          "SET cap=MIN(cap,excluded.cap)", (day, self.cap))
                cap = c.execute("SELECT cap FROM policy WHERE day=?", (day,)).fetchone()[0]
                used = c.execute("SELECT COALESCE(SUM(COALESCE(charged,reserved)),0) "
                                 "FROM reservation WHERE day=?", (day,)).fetchone()[0]
                if used + amount > cap:
                    c.rollback()
                    raise BackupUnavailable("오늘 사용할 수 있는 백업 AI 사용량을 모두 썼습니다.")
                c.execute("INSERT INTO reservation VALUES(?,?,?,NULL)", (token, day, amount))
                c.commit()
            return token
        except (sqlite3.Error, OSError):
            raise BackupUnavailable("백업 AI 사용량을 확인할 수 없어 요청을 중단했습니다.") from None

    def settle(self, token, usage):
        # Missing usage or ambiguous network failure keeps the entire reservation.
        if not isinstance(usage, dict):
            return
        p, o = usage.get("prompt_tokens"), usage.get("completion_tokens")
        if type(p) is not int or type(o) is not int or p < 0 or o < 0 or p + o == 0:
            return
        try:
            with closing(self._connect()) as c:
                c.execute("UPDATE reservation SET charged=? WHERE id=? AND charged IS NULL",
                          (p + o, token))
        except (sqlite3.Error, OSError):
            # The reservation remains counted; never release it optimistically.
            return

    def status(self):
        """Bounded, read-only diagnostics; no request content is stored."""
        day = self.clock().astimezone(timezone.utc).date().isoformat()
        try:
            uri = Path(self.path).as_uri() + "?mode=ro"
            with closing(sqlite3.connect(uri, uri=True, timeout=3)) as c:
                policy = c.execute("SELECT cap FROM policy WHERE day=?", (day,)).fetchone()
                row = c.execute("SELECT COALESCE(SUM(COALESCE(charged,reserved)),0), COUNT(*) "
                                "FROM reservation WHERE day=?", (day,)).fetchone()
            cap = min(self.cap, policy[0]) if policy else self.cap
            return {"utc_day": day, "cap": cap, "used_or_reserved": row[0],
                    "remaining": max(0, cap-row[0]), "requests": row[1]}
        except (sqlite3.Error, OSError):
            return {"utc_day": day, "available": False}


def canonical_messages(messages):
    """Remove Gemini-only thought signatures when crossing provider boundaries."""
    out = []
    for msg in messages:
        item = {k: copy.deepcopy(msg[k]) for k in ("role", "content", "name", "tool_call_id")
                if k in msg}
        if msg.get("tool_calls"):
            item["tool_calls"] = [
                {"id": c["id"], "type": "function",
                 "function": {k: c["function"][k] for k in ("name", "arguments")}}
                for c in msg["tool_calls"]
            ]
        out.append(item)
    return out


def reservation_size(payload):
    # UTF-8 bytes conservatively bound ordinary text BPE tokens. Add framing and
    # schema overhead rather than estimating Korean tokens from character count.
    if any(m.get("content") is not None and not isinstance(m["content"], str)
           for m in payload.get("messages", [])):
        raise BackupUnavailable("이 형식의 첨부 자료는 백업 AI로 처리할 수 없습니다.")
    encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    if len(encoded) > 180_000:
        raise BackupUnavailable("입력 내용이 너무 길어 백업 AI로 처리할 수 없습니다.")
    return (len(encoded) + 1024 + 128 * len(payload.get("messages", []))
            + 256 * len(payload.get("tools", [])) + payload["max_completion_tokens"])


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _send(payload, key, timeout):
    req = Request(API_URL, data=json.dumps(payload).encode("utf-8"), method="POST",
                  headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    # Fixed official destination, no automatic retries or redirects with a key.
    with build_opener(NoRedirect).open(req, timeout=timeout) as response:
        return json.load(response)


def complete(messages, tools=None, max_tokens=1024, timeout=20, send=None):
    if not enabled() or os.environ.get("OPENAI_FALLBACK_ELIGIBLE_CONFIRMED") != "1":
        raise BackupUnavailable("백업 AI의 무료 사용 조건이 아직 확인되지 않았습니다.")
    if tools and os.environ.get("OPENAI_FALLBACK_TOOLS_VERIFIED") != "1":
        raise BackupUnavailable("업무 조회용 백업 AI의 무료 적용 확인이 필요합니다.")
    key = api_key()
    path = os.environ.get("OPENAI_FALLBACK_BUDGET_DB", "").strip()
    if not key or not path or not Path(path).is_absolute():
        raise BackupUnavailable("백업 AI 연결 설정을 확인해야 합니다.")
    # No configurable upstream/model: the sharing offer and budget are model-group specific.
    output = min(max(1, int(max_tokens)), 1024)
    payload = {"model": MODEL, "messages": canonical_messages(messages),
               "max_completion_tokens": output, "reasoning_effort": "none", "store": False}
    if tools:
        payload["tools"] = copy.deepcopy(tools)
    budget = Budget(path, int(os.environ.get("OPENAI_FALLBACK_DAILY_TOKENS", "2000000")))
    reservation = budget.reserve(reservation_size(payload))
    try:
        data = (send or _send)(payload, key, min(float(timeout), 30))
    except HTTPError as e:
        raise BackupUnavailable(f"백업 AI가 요청을 처리하지 못했습니다. (HTTP {e.code})") from None
    except Exception:
        raise BackupUnavailable("백업 AI에 연결하지 못했습니다.") from None
    if not isinstance(data, dict):
        raise BackupUnavailable("백업 AI 응답을 확인하지 못했습니다.")
    budget.settle(reservation, data.get("usage"))
    return data


if __name__ == "__main__":
    path = os.environ.get("OPENAI_FALLBACK_BUDGET_DB", "")
    result = {"enabled": enabled(),
              "eligibility_confirmed": os.environ.get("OPENAI_FALLBACK_ELIGIBLE_CONFIRMED") == "1",
              "tool_billing_verified": os.environ.get("OPENAI_FALLBACK_TOOLS_VERIFIED") == "1",
              "key_present": bool(api_key()), "model": MODEL}
    if path and Path(path).is_absolute():
        result["budget"] = Budget(path, int(os.environ.get("OPENAI_FALLBACK_DAILY_TOKENS", "2000000"))).status()
    print(json.dumps(result, ensure_ascii=False))
