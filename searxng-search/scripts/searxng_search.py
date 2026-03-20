#!/usr/bin/env python3
"""Minimal SearXNG search client for OpenClaw skills."""

from __future__ import annotations

import argparse
import base64
import json
import os
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

DEFAULT_TIMEOUT = 20.0
TRUE_VALUES = {"1", "true", "yes", "on"}
VALID_TIME_RANGES = {"day", "month", "year"}


class SearchError(Exception):
    """Expected runtime error with user-safe message."""


def is_truthy(value: str | None) -> bool:
    return (value or "").strip().lower() in TRUE_VALUES


def normalize_base_url(value: str | None) -> str:
    if not value or not value.strip():
        raise SearchError(
            "Missing SearXNG base URL. Set SEARXNG_URL or pass --url https://your-searxng.example"
        )
    parsed = urllib.parse.urlparse(value.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise SearchError(f"Invalid SearXNG URL: {value!r}. Expected http(s)://host")
    path = parsed.path.rstrip("/")
    return urllib.parse.urlunparse((parsed.scheme, parsed.netloc, path, "", "", ""))


def parse_timeout(value: str | None) -> float:
    raw = value if value is not None else os.environ.get("SEARXNG_TIMEOUT")
    if raw in (None, ""):
        return DEFAULT_TIMEOUT
    try:
        timeout = float(raw)
    except ValueError as exc:
        raise SearchError(f"Invalid timeout: {raw!r}. Expected a number of seconds.") from exc
    if timeout <= 0:
        raise SearchError(f"Invalid timeout: {raw!r}. Expected a positive number of seconds.")
    return timeout


def parse_headers(items: list[str], env_json: str | None) -> dict[str, str]:
    headers: dict[str, str] = {}
    if env_json:
        try:
            parsed = json.loads(env_json)
        except json.JSONDecodeError as exc:
            raise SearchError(f"Invalid SEARXNG_HEADERS_JSON: {exc.msg}") from exc
        if not isinstance(parsed, dict):
            raise SearchError("Invalid SEARXNG_HEADERS_JSON: expected a JSON object of header names to values")
        for key, value in parsed.items():
            headers[str(key)] = str(value)

    for item in items:
        if ":" not in item:
            raise SearchError(f"Invalid header {item!r}. Expected 'Name: value'.")
        name, value = item.split(":", 1)
        name = name.strip()
        value = value.strip()
        if not name:
            raise SearchError(f"Invalid header {item!r}. Header name cannot be empty.")
        headers[name] = value
    return headers


def build_auth_header(token: str | None, basic_auth: str | None) -> str | None:
    if token:
        return f"Bearer {token}"
    if basic_auth:
        encoded = base64.b64encode(basic_auth.encode("utf-8")).decode("ascii")
        return f"Basic {encoded}"
    return None


def parse_engines(raw: str | None) -> str | None:
    if raw is None:
        return None
    engines = [item.strip() for item in raw.split(",") if item.strip()]
    if not engines:
        raise SearchError("Invalid engines: expected a comma-separated list like google,baidu")
    return ",".join(engines)


def build_search_url(
    base_url: str,
    query: str,
    category: str | None,
    language: str | None,
    time_range: str | None,
    engines: str | None,
) -> str:
    q = (query or "").strip()
    if not q:
        raise SearchError("Missing query. Pass --query 'your search terms'.")
    if time_range and time_range not in VALID_TIME_RANGES:
        allowed = ", ".join(sorted(VALID_TIME_RANGES))
        raise SearchError(f"Invalid time range: {time_range!r}. Expected one of: {allowed}")

    params = {"q": q, "format": "json"}
    if category:
        params["categories"] = category
    if language:
        params["language"] = language
    if time_range:
        params["time_range"] = time_range
    if engines:
        params["engines"] = parse_engines(engines)
    return f"{base_url}/search?{urllib.parse.urlencode(params)}"


def create_ssl_context(skip_verify: bool) -> ssl.SSLContext:
    if not skip_verify:
        return ssl.create_default_context()
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    return context


def sanitize_response_payload(payload: dict[str, Any], limit: int) -> dict[str, Any]:
    results = payload.get("results")
    if not isinstance(results, list):
        results = []

    limited_results = []
    for item in results[:limit]:
        if not isinstance(item, dict):
            continue
        limited_results.append(
            {
                "title": item.get("title"),
                "url": item.get("url"),
                "content": item.get("content"),
                "engine": item.get("engine"),
                "category": item.get("category"),
                "publishedDate": item.get("publishedDate"),
                "score": item.get("score"),
                "thumbnail": item.get("thumbnail"),
            }
        )

    suggestions = payload.get("suggestions")
    if not isinstance(suggestions, list):
        suggestions = []

    infoboxes = payload.get("infoboxes")
    if not isinstance(infoboxes, list):
        infoboxes = []

    answers = payload.get("answers")
    if not isinstance(answers, list):
        answers = []

    return {
        "query": payload.get("query"),
        "engines": payload.get("engines"),
        "number_of_results": payload.get("number_of_results"),
        "results_count": len(limited_results),
        "results": limited_results,
        "suggestions": suggestions,
        "answers": answers,
        "infoboxes": infoboxes,
        "corrections": payload.get("corrections"),
        "unresponsive_engines": payload.get("unresponsive_engines", []),
    }


def fetch_json(url: str, headers: dict[str, str], timeout: float, skip_verify: bool) -> dict[str, Any]:
    request = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(
            request, timeout=timeout, context=create_ssl_context(skip_verify)
        ) as response:
            charset = response.headers.get_content_charset() or "utf-8"
            body = response.read().decode(charset, errors="replace")
    except urllib.error.HTTPError as exc:
        snippet = exc.read(400).decode("utf-8", errors="replace").strip()
        message = f"SearXNG HTTP error {exc.code} for {url}"
        if snippet:
            message += f": {snippet}"
        raise SearchError(message) from exc
    except urllib.error.URLError as exc:
        reason = getattr(exc, "reason", exc)
        raise SearchError(f"Failed to reach SearXNG at {url}: {reason}") from exc
    except ssl.SSLError as exc:
        raise SearchError(f"TLS verification failed for {url}: {exc}") from exc

    try:
        payload = json.loads(body)
    except json.JSONDecodeError as exc:
        snippet = body[:400].replace("\n", " ").strip()
        raise SearchError(
            f"SearXNG returned invalid JSON for {url}: {exc.msg}. Response starts with: {snippet!r}"
        ) from exc
    if not isinstance(payload, dict):
        raise SearchError(f"Unexpected SearXNG response for {url}: expected a JSON object")
    return payload


def render_text(data: dict[str, Any]) -> str:
    lines = [f"Query: {data.get('query')}", f"Results: {data.get('results_count')}"]
    for index, item in enumerate(data.get("results", []), start=1):
        title = item.get("title") or "(no title)"
        url = item.get("url") or ""
        snippet = (item.get("content") or "").strip()
        lines.append(f"{index}. {title}")
        if url:
            lines.append(f"   {url}")
        if snippet:
            lines.append(f"   {snippet}")
    return "\n".join(lines)


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Query a SearXNG instance and return JSON results")
    parser.add_argument("--query", "-q", required=True, help="Search query")
    parser.add_argument("--category", help="SearXNG category, for example general/news/images/videos")
    parser.add_argument("--language", help="Search language, for example en or zh-CN")
    parser.add_argument("--time-range", choices=sorted(VALID_TIME_RANGES), help="Time filter: day, month, or year")
    parser.add_argument("--engines", help="Comma-separated SearXNG engines, for example google,baidu. Overrides SEARXNG_ENGINES.")
    parser.add_argument("--limit", type=int, default=5, help="Maximum number of results to return (default: 5)")
    parser.add_argument("--format", choices=["json", "text"], default="json", help="Output format (default: json)")
    parser.add_argument("--url", help="SearXNG base URL. Overrides SEARXNG_URL.")
    parser.add_argument("--timeout", help="Request timeout in seconds. Overrides SEARXNG_TIMEOUT.")
    parser.add_argument("--header", action="append", default=[], help="Custom request header in 'Name: value' form. Repeatable.")
    parser.add_argument("--auth-token", help="Bearer token. Overrides SEARXNG_AUTH_TOKEN.")
    parser.add_argument("--basic-auth", help="Basic auth as username:password. Overrides SEARXNG_BASIC_AUTH.")
    parser.add_argument("--insecure-skip-verify", action="store_true", help="Disable TLS certificate verification. Use only for trusted internal instances.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv or sys.argv[1:])
    try:
        if args.limit <= 0:
            raise SearchError(f"Invalid limit: {args.limit}. Expected a positive integer.")

        base_url = normalize_base_url(args.url or os.environ.get("SEARXNG_URL"))
        timeout = parse_timeout(args.timeout)
        headers = parse_headers(args.header, os.environ.get("SEARXNG_HEADERS_JSON"))
        headers.setdefault("Accept", "application/json")
        headers.setdefault("User-Agent", "openclaw-searxng-search/1.0")

        auth_header = build_auth_header(
            args.auth_token or os.environ.get("SEARXNG_AUTH_TOKEN"),
            args.basic_auth or os.environ.get("SEARXNG_BASIC_AUTH"),
        )
        if auth_header:
            headers["Authorization"] = auth_header

        url = build_search_url(
            base_url,
            args.query,
            args.category,
            args.language,
            args.time_range,
            args.engines or os.environ.get("SEARXNG_ENGINES"),
        )
        payload = fetch_json(
            url=url,
            headers=headers,
            timeout=timeout,
            skip_verify=args.insecure_skip_verify or is_truthy(os.environ.get("SEARXNG_INSECURE_SKIP_VERIFY")),
        )
        result = sanitize_response_payload(payload, args.limit)
        if args.format == "text":
            print(render_text(result))
        else:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except SearchError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
