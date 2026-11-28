#!/usr/bin/env python3
"""BBXY daily check-in using the current v1 API.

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
        "Referer": f"{BASE_URL}/v2/login" if not token else f"{BASE_URL}/user",
        "User-Agent": USER_AGENT,
    }

    if token:
        # BBXY's current frontend sends auth_data directly in Authorization.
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
        raise RuntimeError(f"HTTP {exc.code} at {exc.geturl()}: {body[:1000]}") from exc
    except URLError as exc:
        raise RuntimeError(f"Network error: {exc.reason}") from exc


def login(email: str, password: str) -> str:
    result = post_json(LOGIN_URL, {"email": email, "password": password})
    data = result.get("data")

    if not isinstance(data, dict):
        raise RuntimeError(
            "Login response does not contain a data object: "
            + json.dumps(result, ensure_ascii=False)[:500]
        )

    if data.get("second_factor"):
        raise RuntimeError("BBXY account requires two-factor authentication.")

    token = str(data.get("auth_data") or "").strip()
    if not token:
        safe = {k: ("***" if k == "auth_data" else v) for k, v in data.items()}
        raise RuntimeError(
            "Login succeeded but auth_data token is missing: "
            + json.dumps(safe, ensure_ascii=False)[:500]
        )

    # Never print auth_data. The short non-auth token returned by the site is
    # also omitted to keep workflow logs free of account credentials/session data.
    safe_data = {
        k: ("***" if k in {"auth_data", "token"} else v)
        for k, v in data.items()
    }
    print("Login succeeded: " + json.dumps({"data": safe_data}, ensure_ascii=False))
    return token


def main() -> int:
    email = os.getenv("BBXY_EMAIL", "").strip()
    password = os.getenv("BBXY_PASSWORD", "")

    if not email or not password:
        print("ERROR: BBXY_EMAIL and BBXY_PASSWORD must be configured.", file=sys.stderr)
        return 2

    try:
        token = login(email, password)
        result = post_json(CHECKIN_URL, {}, token=token)
        data = result.get("data")

        if not isinstance(data, dict):
            raise RuntimeError(
                "Unexpected check-in response: "
                + json.dumps(result, ensure_ascii=False)[:1000]
            )

        code = str(data.get("code") or "")
        message = str(data.get("msg") or data.get("message") or "")

        print(
            "Check-in response: "
            + json.dumps(
                {"data": {"code": code, "msg": message}},
                ensure_ascii=False,
            )
        )

        if code == "ok":
            print(f"BBXY check-in succeeded: {message or 'success'}")
            return 0

        if code == "already":
            print(f"BBXY already checked in today: {message or 'already checked in'}")
            return 0

        raise RuntimeError(
            f"Check-in failed: code={code or 'unknown'}, "
            f"message={message or 'unknown error'}"
        )
    except RuntimeError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
