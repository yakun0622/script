#!/usr/bin/env python3
"""BBXY daily check-in using the current v1 API.

Credentials are read from:
- BBXY_EMAIL
- BBXY_PASSWORD
"""

from __future__ import annotations

import json
import os
import re
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlparse
from urllib.request import Request, build_opener

BASE_URL = "https://cn4.cardsakura.buzz"
API_BASE = f"{BASE_URL}/api/v1"
LOGIN_URL = f"{API_BASE}/bbxy/passport/login"
CHECKIN_URL = f"{BASE_URL}/user/checkin"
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
        # Current BBXY frontend sends the token value directly, without "Bearer ".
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


def login(email: str, password: str) -> tuple[str, dict]:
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

    safe_data = {k: ("***" if k == "auth_data" else v) for k, v in data.items()}
    print(
        "Login succeeded: "
        + json.dumps({"data": safe_data}, ensure_ascii=False)
    )
    return token, result



def diagnose_checkin_route() -> None:
    """Inspect the public user SPA assets for the current check-in API path."""
    print("DIAG: probing current user-center check-in route.")
    opener = build_opener()
    req = Request(
        f"{BASE_URL}/user",
        method="GET",
        headers={"Accept": "text/html,*/*", "User-Agent": USER_AGENT},
    )
    try:
        with opener.open(req, timeout=TIMEOUT) as response:
            html = response.read(800_000).decode("utf-8", errors="replace")
            final_url = response.geturl()
            print(
                f"DIAG: user page status={response.status} "
                f"final_url={final_url}"
            )
    except Exception as exc:
        print(f"DIAG: user page fetch failed: {exc}")
        return

    script_srcs = re.findall(
        r"<script[^>]+src=[\"']([^\"']+)[\"']",
        html,
        flags=re.IGNORECASE,
    )
    queue: list[str] = []
    for src in script_srcs:
        asset_url = urljoin(final_url, src)
        if urlparse(asset_url).netloc == urlparse(BASE_URL).netloc:
            queue.append(asset_url)

    seen: set[str] = set()
    hits: list[tuple[str, str]] = []

    while queue and len(seen) < 60:
        asset_url = queue.pop(0)
        if asset_url in seen:
            continue
        seen.add(asset_url)
        try:
            asset_req = Request(asset_url, headers={"User-Agent": USER_AGENT})
            with opener.open(asset_req, timeout=TIMEOUT) as response:
                js = response.read(2_000_000).decode("utf-8", errors="replace")
        except Exception as exc:
            print(f"DIAG: asset fetch failed: {asset_url}: {exc}")
            continue

        low = js.lower()
        for keyword in ("checkin", "check-in", "签到", "traffic"):
            start_pos = 0
            while True:
                pos = low.find(keyword.lower(), start_pos)
                if pos < 0:
                    break
                start = max(0, pos - 900)
                end = min(len(js), pos + 1600)
                snippet = js[start:end].replace("\n", " ")
                hits.append((asset_url.rsplit("/", 1)[-1], snippet))
                start_pos = pos + len(keyword)
                if len(hits) >= 30:
                    break
            if len(hits) >= 30:
                break

        child_refs = re.findall(
            r"[\"']([^\"']+\.js(?:\?[^\"']*)?)[\"']",
            js,
            flags=re.IGNORECASE,
        )
        for child_ref in child_refs:
            child_url = urljoin(asset_url, child_ref)
            if (
                urlparse(child_url).netloc == urlparse(BASE_URL).netloc
                and child_url not in seen
                and child_url not in queue
            ):
                queue.append(child_url)

    print(f"DIAG: scanned user JS assets: {sorted(seen)}")
    for filename, snippet in hits[:30]:
        print(f"DIAG: check-in candidate in {filename}: {snippet}")


def is_already_checked_in(message: str) -> bool:
    normalized = message.lower()
    return any(
        keyword in normalized
        for keyword in ("已签到", "已经签到", "重复签到", "already", "checked in")
    )


def main() -> int:
    email = os.getenv("BBXY_EMAIL", "").strip()
    password = os.getenv("BBXY_PASSWORD", "")

    if not email or not password:
        print("ERROR: BBXY_EMAIL and BBXY_PASSWORD must be configured.", file=sys.stderr)
        return 2

    try:
        token, _ = login(email, password)
        try:
            result = post_json(CHECKIN_URL, {}, token=token)
        except RuntimeError as exc:
            if "HTTP 404" in str(exc) or "not valid JSON" in str(exc):
                diagnose_checkin_route()
            raise
        print("Check-in response: " + json.dumps(result, ensure_ascii=False))

        message = str(result.get("msg") or result.get("message") or "")

        # Legacy-compatible success response.
        if result.get("ret") == 1:
            print(f"BBXY check-in succeeded: {message or 'success'}")
            return 0

        # Current API may wrap success under data without ret.
        if result.get("success") is True or (
            "data" in result and result.get("ret") is None and not result.get("error")
        ):
            print(f"BBXY check-in succeeded: {message or 'success'}")
            return 0

        if is_already_checked_in(message):
            print(f"BBXY already checked in today: {message}")
            return 0

        raise RuntimeError(f"Check-in failed: {message or result}")
    except RuntimeError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
