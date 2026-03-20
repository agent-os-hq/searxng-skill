---
name: searxng-search
description: Query a SearXNG instance and return structured search results. Use when you need private metasearch via a self-hosted or custom SearXNG endpoint, including web/news/image/video/general search with query, category, language, time-range, engine-selection, and result-limit controls.
metadata: {"openclaw":{"emoji":"🔎","requires":{"bins":["python3"],"env":["SEARXNG_URL"]}}}
---

Use the bundled script for SearXNG searches.

Basic JSON search

```bash
python3 {baseDir}/scripts/searxng_search.py --query "openclaw" --limit 5
```

Common filters

```bash
python3 {baseDir}/scripts/searxng_search.py \
  --query "rust async runtime" \
  --category general \
  --language en \
  --time-range month \
  --engines google,baidu \
  --limit 10
```

Text output for quick reading

```bash
python3 {baseDir}/scripts/searxng_search.py --query "searxng" --format text --limit 5
```

Environment

- `SEARXNG_URL` (required): base URL of the SearXNG instance, for example `https://search.example.com`.
- `SEARXNG_AUTH_TOKEN` (optional): bearer token sent as `Authorization: Bearer ...`.
- `SEARXNG_BASIC_AUTH` (optional): basic auth in `username:password` form.
- `SEARXNG_HEADERS_JSON` (optional): JSON object merged into request headers.
- `SEARXNG_TIMEOUT` (optional): request timeout in seconds. Default `20`.
- `SEARXNG_ENGINES` (optional): comma-separated engine list such as `google,baidu`. Overridden by `--engines`.
- `SEARXNG_INSECURE_SKIP_VERIFY` (optional): set to `1`, `true`, or `yes` only when you intentionally need to disable TLS verification. Default is secure verification enabled.

Behavior

- Prefer `--format json` unless the user explicitly wants prose.
- Use `--engines` or `SEARXNG_ENGINES` to pin the metasearch to specific backends such as Google or 百度.
- The script requests `format=json` from SearXNG and emits structured JSON by default.
- `--limit` is enforced client-side to keep output stable even if the server ignores count hints.
- Pass custom headers with repeated `--header 'Name: value'` or via `SEARXNG_HEADERS_JSON`.
- If both `SEARXNG_AUTH_TOKEN` and `SEARXNG_BASIC_AUTH` are set, bearer token wins.
- Do not disable TLS verification unless the user explicitly accepts that risk.

Failure handling

- Missing `SEARXNG_URL`: exit non-zero with a clear setup error.
- HTTP errors: print status code, response snippet, and the target URL without leaking authorization headers.
- Invalid JSON or malformed header env: exit non-zero with a clear parsing error.
