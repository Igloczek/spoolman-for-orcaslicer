"""The HTTP client's errors: each says what is wrong and shows the address without user:password."""

import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from spoolman_for_orcaslicer.spoolman import Spoolman, SpoolmanError


class Server:
    """A local HTTP server answering every request with one status and body."""

    def __init__(self, status: int, body: bytes):
        class Handler(BaseHTTPRequestHandler):
            def answer(self):
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            do_GET = do_PATCH = answer  # noqa: N815 (BaseHTTPRequestHandler names)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class Errors(unittest.TestCase):
    def error(self, url, status=200, body=b"", method="GET"):
        server = Server(status, body)
        try:
            with self.assertRaises(SpoolmanError) as ctx:
                Spoolman(url.format(port=server.port), timeout=5).request(method, "/api/v1/info")
        finally:
            server.close()
        return str(ctx.exception)

    def test_only_http_addresses_are_contacted(self):
        for url in ("ftp://me:s3cret@spoolman.test", "file:///etc/passwd", "https:///no-host"):
            with self.subTest(url=url), self.assertRaises(SpoolmanError) as ctx:
                Spoolman(url).request("GET", "/api/v1/info")
            self.assertIn("Not an http(s) address", str(ctx.exception))
            self.assertNotIn("s3cret", str(ctx.exception))
        with self.assertRaises(SpoolmanError) as ctx:
            Spoolman("ftp://me:s3cret@spoolman.test").request("GET", "/api/v1/info")
        self.assertIn("ftp://spoolman.test", str(ctx.exception))

    def test_http_error_names_the_request(self):
        message = self.error("http://me:s3cret@127.0.0.1:{port}", status=404, body=b'{"detail": "no"}')
        self.assertEqual(message, "Spoolman GET /api/v1/info: HTTP 404")

    def test_answer_that_is_not_json_shows_the_redacted_address(self):
        message = self.error("http://me:s3cret@127.0.0.1:{port}", body=b"<html>a router login page</html>")
        self.assertIn("didn't answer with JSON", message)
        self.assertIn("is http://127.0.0.1:", message)
        self.assertNotIn("s3cret", message)
        self.assertNotIn("me:", message)

    def test_empty_answer_is_none(self):
        server = Server(200, b"")
        try:
            self.assertIsNone(Spoolman(f"127.0.0.1:{server.port}").request("PATCH", "/api/v1/filament/1", {}))
        finally:
            server.close()


if __name__ == "__main__":
    unittest.main()
