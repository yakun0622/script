#!/usr/bin/env python3
"""BBXY daily check-in.

Credentials are read from environment variables:
- BBXY_EMAIL
- BBXY_PASSWORD
"""

from __future__ import annotations

import json
import os
import re
import sys
import uuid
from http.cookiejar import CookieJar
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlparse
from urllib.request import HTTPCookieProcessor, Request, build_opener

BASE_URL = "https://cn4.cardsakura.buzz"
LOGIN_URL = f"{BASE_URL}/v2/login"
CHECKIN_URL = f"{BASE_URL}/user/checkin"
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/150.0.0.0 Safari/537.36"
)
TIMEOUT = 30


def build_multipart(fields: dict[str, str]) -> tuple[bytes, str]:
    boundary = f"----WebKitFormBoundary{uuid.uuid4().hex}"
    parts: list[bytes] = []

    for name, value in fields.items():
        parts.extend(
            [
                f"--{boundary}\r\n".encode(),
                f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode(),
                value.encode("utf-8"),
                b"\r\n",
            ]
        )

    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), boundary


def parse_json(raw: bytes) -> dict:
    text = raw.decode("utf-8", errors="replace")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Response is not valid JSON: {text[:500]}") from exc

    if not isinstance(data, dict):
        raise RuntimeError(f"Unexpected JSON response: {data!r}")
    return data


def request_json(opener, request: Request) -> dict:
    try:
        with opener.open(request, timeout=TIMEOUT) as response:
            return parse_json(response.read())
    except HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        allow = exc.headers.get("Allow", "")
        final_url = exc.geturl()
        details = f"HTTP {exc.code} at {final_url}"
        if allow:
            details += f" (Allow: {allow})"
        raise RuntimeError(f"{details}: {body[:500]}") from exc
    except URLError as exc:
        raise RuntimeError(f"Network error: {exc.reason}") from exc


def _extract_candidates(text: str) -> list[str]:
    patterns = [
        r"[\"']([^\"']*(?:login|signin|sign-in|auth)[^\"']*)[\"']",
        r"[\"']([^\"']*(?:checkin|check-in)[^\"']*)[\"']",
        r"[\"']((?:/api|/v[0-9]+|/user|/auth)/[^\"']+)[\"']",
    ]
    values: set[str] = set()
    for pattern in patterns:
        for match in re.findall(pattern, text, flags=re.IGNORECASE):
            value = match.strip()
            if 1 < len(value) < 300:
                values.add(value)
    return sorted(values)


def diagnose_login_page(opener) -> None:
    """Print non-secret route hints when the login POST starts returning 405."""
    print("DIAG: probing current login page/routes (no credentials are printed).")
    req = Request(
        LOGIN_URL,
        method="GET",
        headers={"Accept": "text/html,*/*", "User-Agent": USER_AGENT},
    )
    try:
        with opener.open(req, timeout=TIMEOUT) as response:
            html = response.read(512_000).decode("utf-8", errors="replace")
            final_url = response.geturl()
            print(
                "DIAG: login GET "
                f"status={response.status} final_url={final_url} "
                f"content_type={response.headers.get('Content-Type', '')}"
            )
    except Exception as exc:  # diagnostic only
        print(f"DIAG: login GET failed: {exc}")
        return

    form_actions = sorted(
        set(re.findall(r"<form[^>]+action=[\"']([^\"']+)[\"']", html, re.IGNORECASE))
    )
    print(f"DIAG: form actions: {form_actions[:20]}")

    inline_candidates = _extract_candidates(html)
    print(f"DIAG: HTML route candidates: {inline_candidates[:50]}")

    script_srcs = re.findall(
        r"<script[^>]+src=[\"']([^\"']+)[\"']", html, flags=re.IGNORECASE
    )
    script_urls: list[str] = []
    for src in script_srcs:
        absolute = urljoin(final_url, src)
        if urlparse(absolute).netloc == urlparse(BASE_URL).netloc:
            script_urls.append(absolute)

    print(f"DIAG: same-origin scripts: {script_urls[:20]}")

    asset_candidates: set[str] = set()
    queue = list(script_urls[:12])
    seen: set[str] = set()

    while queue and len(seen) < 30:
        asset_url = queue.pop(0)
        if asset_url in seen:
            continue
        seen.add(asset_url)

        try:
            asset_req = Request(asset_url, headers={"User-Agent": USER_AGENT})
            with opener.open(asset_req, timeout=TIMEOUT) as response:
                js = response.read(1_500_000).decode("utf-8", errors="replace")
            asset_candidates.update(_extract_candidates(js))

            if "Login-" in asset_url:
                print(
                    f"DIAG: {asset_url.rsplit('/', 1)[-1]} prefix: "
                    + js[:3500].replace("\n", " ")
                )

            if "auth-" in asset_url:
                for auth_keyword in ("authorization", "token", "second_factor", "session"):
                    auth_pos = js.lower().find(auth_keyword)
                    if auth_pos >= 0:
                        auth_start = max(0, auth_pos - 1200)
                        auth_end = min(len(js), auth_pos + 2200)
                        print(
                            f"DIAG: {asset_url.rsplit('/', 1)[-1]} "
                            f"snippet around {auth_keyword}: "
                            + js[auth_start:auth_end].replace("\n", " ")
                        )

            if any(name in asset_url for name in ("Login-", "api-")):
                route_strings = sorted(
                    {
                        value
                        for value in re.findall(r"[\"'](/[^\"']{1,180})[\"']", js)
                        if " " not in value
                        and not value.startswith("//")
                        and not value.endswith((".css", ".svg", ".png", ".jpg", ".webp", ".woff", ".woff2"))
                    }
                )
                print(f"DIAG: routes in {asset_url.rsplit('/', 1)[-1]}: {route_strings[:200]}")

                for keyword in ("login", "passwd", "password", "email", "access_token", "authorization", "localstorage", "session", "token", "set-cookie", "async function c", "function f", "remember"):
                    pos = js.lower().find(keyword)
                    if pos >= 0:
                        start = max(0, pos - 1000)
                        end = min(len(js), pos + 1800)
                        snippet = js[start:end].replace("\n", " ")
                        print(
                            f"DIAG: {asset_url.rsplit('/', 1)[-1]} "
                            f"snippet around {keyword}: {snippet}"
                        )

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
        except Exception as exc:  # diagnostic only
            print(f"DIAG: asset fetch failed: {asset_url}: {exc}")

    print(f"DIAG: scanned JS assets: {sorted(seen)}")
    print(f"DIAG: JS route candidates: {sorted(asset_candidates)[:200]}")


def login(opener, email: str, password: str) -> dict:
    body, boundary = build_multipart(
        {
            "email": email,
            "passwd": password,
            "code_2fa": "",
            "2fa-code": "",
        }
    )

    request = Request(
        LOGIN_URL,
        data=body,
        method="POST",
        headers={
            "Accept": "application/json, text/javascript, */*; q=0.01",
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Origin": BASE_URL,
            "Referer": LOGIN_URL,
            "User-Agent": USER_AGENT,
            "X-Requested-With": "XMLHttpRequest",
        },
    )
    try:
        return request_json(opener, request)
    except RuntimeError as exc:
        if "HTTP 405" in str(exc):
            diagnose_login_page(opener)
        raise


def checkin(opener) -> dict:
    request = Request(
        CHECKIN_URL,
        data=b"",
        method="POST",
        headers={
            "Accept": "application/json, text/javascript, */*; q=0.01",
            "Origin": BASE_URL,
            "Referer": f"{BASE_URL}/user",
            "User-Agent": USER_AGENT,
            "X-Requested-With": "XMLHttpRequest",
        },
    )
    return request_json(opener, request)


def is_already_checked_in(message: str) -> bool:
    normalized = message.lower()
    return any(keyword in normalized for keyword in ("已签到", "已经签到", "重复签到", "already"))


def main() -> int:
    email = os.getenv("BBXY_EMAIL", "").strip()
    password = os.getenv("BBXY_PASSWORD", "")

    if not email or not password:
        print("ERROR: BBXY_EMAIL and BBXY_PASSWORD must be configured.", file=sys.stderr)
        return 2

    cookie_jar = CookieJar()
    opener = build_opener(HTTPCookieProcessor(cookie_jar))

    try:
        login_result = login(opener, email, password)
        print(f"Login response: {json.dumps(login_result, ensure_ascii=False)}")
        if login_result.get("ret") != 1:
            raise RuntimeError(f"Login failed: {login_result.get('msg', 'unknown error')}")

        checkin_result = checkin(opener)
        print(f"Check-in response: {json.dumps(checkin_result, ensure_ascii=False)}")

        message = str(checkin_result.get("msg", ""))
        if checkin_result.get("ret") == 1 or is_already_checked_in(message):
            print(f"BBXY check-in succeeded: {message or 'success'}")
            return 0

        raise RuntimeError(f"Check-in failed: {message or checkin_result}")
    except RuntimeError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
