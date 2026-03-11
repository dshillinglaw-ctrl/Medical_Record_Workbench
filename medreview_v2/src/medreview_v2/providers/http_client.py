from __future__ import annotations

import json
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def request_json(
    url: str,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout_seconds: int = 600,
) -> dict[str, Any]:
    merged_headers = {"Content-Type": "application/json"}
    if headers:
        merged_headers.update(headers)

    data = None if payload is None else json.dumps(payload).encode("utf-8")
    request = Request(url, data=data, headers=merged_headers, method=method)

    try:
        with urlopen(request, timeout=timeout_seconds) as response:
            raw_body = response.read().decode("utf-8")
    except HTTPError as exc:
        body_text = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code} calling {url}: {body_text}") from exc
    except URLError as exc:
        raise RuntimeError(f"Could not reach {url}: {exc.reason}") from exc

    try:
        return json.loads(raw_body)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Provider returned invalid JSON from {url}: {raw_body[:500]}") from exc


def get_json(
    url: str,
    headers: dict[str, str] | None = None,
    timeout_seconds: int = 600,
) -> dict[str, Any]:
    return request_json(url, method="GET", headers=headers, timeout_seconds=timeout_seconds)


def post_json(
    url: str,
    payload: dict[str, Any],
    headers: dict[str, str] | None = None,
    timeout_seconds: int = 600,
) -> dict[str, Any]:
    return request_json(
        url,
        method="POST",
        payload=payload,
        headers=headers,
        timeout_seconds=timeout_seconds,
    )
