import json
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

from copilot.llm import ModelAPIError, complete_json


class ModelClientTest(unittest.TestCase):
    def setUp(self):
        self.requests = []
        self.status = 200
        self.reply = {"choices": [{"message": {"content": '{"stage_name":"main_01-07"}'}}]}

        test = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                test.requests.append((self.path, self.headers["Authorization"], payload))
                body = json.dumps(test.reply).encode("utf-8")
                self.send_response(test.status)
                if test.status == 302:
                    self.send_header("Location", "/other-address")
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_args):
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 1)
        self.addCleanup(server.shutdown)
        self.base = f"http://127.0.0.1:{server.server_port}"

    def _complete(self, endpoint: str):
        return complete_json(endpoint, "test-model", "sample-api-key", system="返回 JSON", user="关卡 1-7")

    def test_request_uses_api_base_and_parses_fenced_object(self):
        self.reply["choices"][0]["message"]["content"] = '```json\n{"stage_name":"main_01-07"}\n```'
        self.assertEqual(self._complete(f"{self.base}/v1/"), {"stage_name": "main_01-07"})
        self.assertEqual(self.requests, [(
            "/v1/chat/completions", "Bearer sample-api-key",
            {"model": "test-model", "stream": False, "messages": [
                {"role": "system", "content": "返回 JSON"},
                {"role": "user", "content": "关卡 1-7"},
            ]},
        )])

    def test_redirect_does_not_retry_or_disclose_response(self):
        self.status = 302
        self.reply = {"error": "Bearer sample-api-key"}
        with self.assertRaisesRegex(ModelAPIError, "HTTP 302") as caught:
            self._complete(f"{self.base}/v1/chat/completions")
        self.assertNotIn("sample-api-key", str(caught.exception))
        self.assertEqual([path for path, *_ in self.requests], ["/v1/chat/completions"])

    def test_truncated_reply_is_rejected(self):
        self.reply["choices"][0]["finish_reason"] = "length"
        with self.assertRaisesRegex(ModelAPIError, "被截断"):
            self._complete(f"{self.base}/v1")

    def test_refuses_non_loopback_http(self):
        with self.assertRaisesRegex(ModelAPIError, "HTTPS"):
            self._complete("http://example.com/v1")
