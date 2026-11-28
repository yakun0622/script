#!/usr/bin/env python3
"""BBXY daily check-in using the current API.

Credentials are read from:
- BBXY_EMAIL
- BBXY_PASSWORD
"""

from __future__ import annotations

import json
import os
import sys
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener

BASE_URL = "https://cn4.cardsakura.buzz"
API_BASE = f"{BASE_URL}/api/v1"
LOGIN_URL = f"{API_BASE}/bbxy/passport/login"
CHECKIN_URL = f"{API_BASE}/bbxy/checkin"
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/150.0.0.0 Safari/537.36"
)
TIMEOUT = 30
SENSITIVE_KEYS = {"auth_data", "token", "access_token", "refresh_token", "password", "passwd"}


def sanitize(value):
    if isinstance(value, dict):
        return {
            key: ("***" if str(key).lower() in SENSITIVE_KEYS else sanitize(item))
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [sanitize(item) for item in value]
    return value


def parse_json(raw: bytes) -> dict:
    text = raw.decode("utf-8", errors="replace")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Response is not valid JSON: {text[:500]}") from exc

    if not isinstance(data, dict):
        raise RuntimeError(f"Unexpected JSON response: {data!r}")
    return data


def post_json(url: str, payload: dict, token: str = "") -> dict:
    headers = {
        "Accept": "application/json",
        "Content-Language": "zh-CN",
        "Content-Type": "application/json",
        "Origin": BASE_URL,
        "Referer": f"{BASE_URL}/user" if token else f"{BASE_URL}/v2/login",
        "User-Agent": USER_AGENT,
    }
    if token:
        # BBXY's current frontend stores auth_data and sends it directly.
        headers["Authorization"] = token

    request = Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        method="POST",
        headers=headers,
    )

    try:
        with build_opener().open(request, timeout=TIMEOUT) as response:
            return parse_json(response.read())
    except HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(body)
            body = json.dumps(sanitize(parsed), ensure_ascii=False)
        except json.JSONDecodeError:
            body = body[:500]
        raise RuntimeError(f"HTTP {exc.code} at {exc.geturl()}: {body}") from exc
    except URLError as exc:
        raise RuntimeError(f"Network error: {exc.reason}") from exc


def login(email: str, password: str) -> str:
    result = post_json(LOGIN_URL, {"email": email, "password": password})
    data = result.get("data")

    if not isinstance(data, dict):
        raise RuntimeError(
            "Login response does not contain a data object: "
            + json.dumps(sanitize(result), ensure_ascii=False)[:500]
        )

    if data.get("second_factor"):
        raise RuntimeError(
            "BBXY account requires two-factor authentication; "
            "daily password-only check-in cannot continue."
        )

    token = str(data.get("auth_data") or "").strip()
    if not token:
        raise RuntimeError(
            "Login succeeded but auth_data is missing: "
            + json.dumps(sanitize(result), ensure_ascii=False)[:500]
        )

    print("BBXY login succeeded.")
    return token


def checkin(token: str) -> tuple[str, str]:
    result = post_json(CHECKIN_URL, {}, token=token)
    data = result.get("data")

    if isinstance(data, dict):
        code = str(data.get("code") or "").lower()
        message = str(data.get("msg") or data.get("message") or "")
        if code in {"ok", "already"}:
            return code, message

    # Keep compatibility with the previous endpoint response format.
    message = str(result.get("msg") or result.get("message") or "")
    if result.get("ret") == 1:
        return "ok", message

    normalized = message.lower()
    if any(word in normalized for word in ("已签到", "已经签到", "重复签到", "already")):
        return "already", message

    raise RuntimeError(
        "Check-in failed: " + json.dumps(sanitize(result), ensure_ascii=False)[:1000]
    )


def main() -> int:
    email = os.getenv("BBXY_EMAIL", "").strip()
    password = os.getenv("BBXY_PASSWORD", "")

    if not email or not password:
        print(
            "ERROR: BBXY_EMAIL and BBXY_PASSWORD must be configured.",
            file=sys.stderr,
        )
        return 2

    try:
        token = login(email, password)
        code, message = checkin(token)

        if code == "already":
            print(f"BBXY already checked in today: {message or 'already checked in'}")
        else:
            print(f"BBXY check-in succeeded: {message or 'success'}")
        return 0
    except RuntimeError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
