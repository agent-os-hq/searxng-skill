import base64
import importlib.util
import json
import os
import subprocess
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

MODULE_PATH = Path(__file__).with_name("searxng_search.py")
SPEC = importlib.util.spec_from_file_location("searxng_search", MODULE_PATH)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class CoreTests(unittest.TestCase):
    def test_build_search_url_includes_expected_params(self):
        url = MODULE.build_search_url(
            "https://search.example.com/base",
            query="openclaw skill",
            category="news",
            language="zh-CN",
            time_range="month",
            engines="google, baidu",
        )
        self.assertEqual(
            url,
            "https://search.example.com/base/search?"
            "q=openclaw+skill&format=json&categories=news&language=zh-CN&time_range=month&engines=google%2Cbaidu",
        )


    def test_parse_engines_normalizes_comma_separated_values(self):
        self.assertEqual(MODULE.parse_engines("google, baidu ,google"), "google,baidu,google")
        with self.assertRaises(MODULE.SearchError):
            MODULE.parse_engines(" , ")

    def test_parse_headers_merges_env_and_cli_values(self):
        headers = MODULE.parse_headers(["X-Test: cli"], json.dumps({"X-Test": "env", "X-Other": 1}))
        self.assertEqual(headers, {"X-Test": "cli", "X-Other": "1"})

    def test_build_auth_header_prefers_bearer_token(self):
        self.assertEqual(MODULE.build_auth_header("abc", "user:pass"), "Bearer abc")
        self.assertEqual(
            MODULE.build_auth_header(None, "user:pass"),
            "Basic " + base64.b64encode(b"user:pass").decode("ascii"),
        )


class _Handler(BaseHTTPRequestHandler):
    auth_header = None
    custom_header = None

    def do_GET(self):
        parsed = MODULE.urllib.parse.urlparse(self.path)
        query = MODULE.urllib.parse.parse_qs(parsed.query)
        _Handler.auth_header = self.headers.get("Authorization")
        _Handler.custom_header = self.headers.get("X-Custom")
        payload = {
            "query": query.get("q", [None])[0],
            "engines": query.get("engines", [None])[0],
            "number_of_results": 2,
            "results": [
                {"title": "One", "url": "https://example.com/1", "content": "first", "engine": "dummy"},
                {"title": "Two", "url": "https://example.com/2", "content": "second", "engine": "dummy"},
            ],
            "suggestions": ["suggestion"],
            "answers": [],
            "infoboxes": [],
            "unresponsive_engines": [],
        }
        body = json.dumps(payload).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        return


class CliSmokeTests(unittest.TestCase):
    def test_cli_smoke_json_output(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            env = os.environ.copy()
            env["SEARXNG_URL"] = f"http://127.0.0.1:{server.server_address[1]}"
            env["SEARXNG_AUTH_TOKEN"] = "token-123"
            env["SEARXNG_HEADERS_JSON"] = json.dumps({"X-Custom": "from-env"})
            proc = subprocess.run(
                [
                    sys.executable,
                    str(MODULE_PATH),
                    "--query",
                    "openclaw",
                    "--limit",
                    "1",
                    "--engines",
                    "google, baidu",
                    "--header",
                    "X-Custom: from-cli",
                ],
                env=env,
                check=False,
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            data = json.loads(proc.stdout)
            self.assertEqual(data["query"], "openclaw")
            self.assertEqual(data["engines"], "google,baidu")
            self.assertEqual(data["results_count"], 1)
            self.assertEqual(data["results"][0]["title"], "One")
            self.assertEqual(_Handler.auth_header, "Bearer token-123")
            self.assertEqual(_Handler.custom_header, "from-cli")
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
