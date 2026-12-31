"""The HTTP client's errors: each says what is wrong and shows the address without user:password."""

import http.client
import json
import socket
import socketserver
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

import spoolman_for_orcaslicer.spoolman as spoolman_module
from spoolman_for_orcaslicer.naming import spool_preset_name
from spoolman_for_orcaslicer.spoolman import Spoolman, SpoolmanError, redact_url


class Server:
    """A local HTTP server answering every request with one status and body."""

    def __init__(self, status: int, body: bytes):
        class Handler(BaseHTTPRequestHandler):
            def answer(self):
                self.rfile.read(int(self.headers.get("Content-Length", 0)))  # as in RawServer: unread, it resets
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            do_GET = do_PATCH = answer  # noqa: N815 (BaseHTTPRequestHandler names)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class RawServer:
    """A local server answering every connection with these exact bytes, then closing it."""

    def __init__(self, answer: bytes):
        self.requests = requests = []

        class Handler(socketserver.StreamRequestHandler):
            def handle(self):
                lines = []
                while not lines or lines[-1].strip():
                    lines.append(self.rfile.readline())
                requests.append(b"".join(lines).decode())
                body = next((int(line[15:]) for line in lines if line.lower().startswith(b"content-length:")), 0)
                self.rfile.read(body)  # closing with it unread resets the connection, and Windows drops the answer
                self.wfile.write(answer)

        self.server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True).start()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()


def json_answer(body: bytes) -> bytes:
    return b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n%s" % (len(body), body)


class Addresses(unittest.TestCase):
    """A login that isn't percent-encoded: no part of it is shown, and nothing is sent to the wrong host."""

    LOGINS = (
        "http://us3r:s3cret#x@spoolman.test",
        "http://us3r:s3cret/x@spoolman.test:7912",
        "http://us3r:s3cret?x@spoolman.test",
        "http://us3r:12345?s3cret@spoolman.test",
        "http://us3r:12345#s3cret@spoolman.test/base",
        "http://us3r:12345/s3cret@spoolman.test",
        "us3r:12345/s3cret@spoolman.test",
        "us3r:s3cret://x@spoolman.test",
        "http://us3r:p@s3cret/x@spoolman.test",
        "http://us3r:[s3cret@spoolman.test",
        "http://us3r:s3cret\u2100@spoolman.test",  # urlsplit's error quotes the login
        "https:///us3r:s3cret@spoolman.test",
    )

    def test_login_with_special_characters_is_refused_and_never_shown(self):
        for url in self.LOGINS:
            with (
                self.subTest(url=url),
                mock.patch.object(http.client, "HTTPConnection") as connection,
                mock.patch.object(http.client, "HTTPSConnection") as secure,
            ):
                with self.assertRaises(SpoolmanError) as ctx:
                    Spoolman(url).request("GET", "/api/v1/info")
                self.assertIn("# as %23", str(ctx.exception))  # says what to change
                for part in ("us3r", "s3cret", "12345"):
                    self.assertNotIn(part, str(ctx.exception))
                connection.assert_not_called()
                secure.assert_not_called()

    def test_redacting_such_an_address_never_returns_it(self):
        for url in self.LOGINS:
            with self.subTest(url=url), self.assertRaises(SpoolmanError):
                redact_url(url)

    def test_bad_port_or_host(self):
        for url in ("spoolman.test:port", "spoolman.test:99999", "spoolman.test:0", "http://[::1", "http://[nope]"):
            with self.subTest(url=url), self.assertRaises(SpoolmanError) as ctx:
                Spoolman(url).request("GET", "/api/v1/info")
            self.assertIn("Check the host and the port", str(ctx.exception))

    def test_characters_no_address_has(self):
        for url in ("http://me:s3cret@127.0.0.1:9/my spools", "http://me:s3cret@my host", "http://127.0.0.1:9/ż"):
            with self.subTest(url=url), self.assertRaises(SpoolmanError) as ctx:
                Spoolman(url).request("GET", "/api/v1/info")
            self.assertIn("Not a valid address", str(ctx.exception))
            self.assertNotIn("s3cret", str(ctx.exception))

    def test_ipv6_address(self):
        self.assertEqual(redact_url("http://me:s3cret@[::1]:7912/x"), "http://[::1]:7912/x")
        with (
            mock.patch.object(http.client, "HTTPConnection", side_effect=OSError("stop")) as connection,
            self.assertRaises(SpoolmanError),
        ):
            Spoolman("http://[fd00::12]").request("GET", "/api/v1/info")
        self.assertEqual(connection.call_args.args, ("fd00::12", 80))  # not port 12 of "fd00:"

    def test_request_as_sent(self):
        with RawServer(json_answer(b"{}")) as server:
            Spoolman(f"http://me:p%23%2F%40ss@127.0.0.1:{server.port}/base/").request("GET", "/api/v1/info")
        lines = server.requests[0].split("\r\n")
        self.assertEqual(lines[0], "GET /base/api/v1/info HTTP/1.1")
        self.assertIn(f"Host: 127.0.0.1:{server.port}", lines)
        self.assertIn("Authorization: Basic bWU6cCMvQHNz", lines)  # me:p#/@ss


class HostileAnswers(unittest.TestCase):
    """Whatever answers at the address, the client raises SpoolmanError and nothing else."""

    def call(self, answer, method="spools", *args):
        with RawServer(answer) as server:
            return getattr(Spoolman(f"http://me:s3cret@127.0.0.1:{server.port}", timeout=5), method)(*args)

    def test_answers_that_are_not_http_or_break_off(self):
        for answer in (
            b"SSH-2.0-OpenSSH_9.6\r\n",
            b"",
            b"HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\n[]",
            b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n64\r\n[]",
            b"HTTP/1.1 200 OK\r\n" + b"X: y\r\n" * 200 + b"\r\n[]",
        ):
            with self.subTest(answer=answer[:60]), self.assertRaises(SpoolmanError) as ctx:
                self.call(answer)
            self.assertNotIn("s3cret", str(ctx.exception))

    def test_an_error_tells_whether_the_request_was_certainly_refused(self):
        lost = b"HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\n{}"
        for answer, refused in (
            (b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\n\r\n", True),
            (b"HTTP/1.1 404 Not Found\r\nContent-Length: 100\r\n\r\nbroken off", True),
            (b"HTTP/1.1 504 Gateway Timeout\r\nContent-Length: 0\r\n\r\n", False),
            (lost, False),
            (b"HTTP/1.1 302 Found\r\nLocation: /login\r\nContent-Length: 0\r\n\r\n", False),
            (b"", False),
        ):
            with self.subTest(answer=answer[:30]), self.assertRaises(SpoolmanError) as ctx:
                self.call(answer, "use", 1, 2.5)
            self.assertEqual(ctx.exception.refused, refused)
        for error in (TimeoutError("timed out"), OSError(113, "No route to host")):
            connect = mock.patch.object(socket, "create_connection", side_effect=error)
            with self.subTest(error=error), connect, self.assertRaises(SpoolmanError) as ctx:
                Spoolman("http://127.0.0.1").use(1, 2.5)
            self.assertTrue(ctx.exception.refused)  # no connection, no request
        with RawServer(b"") as server:
            closed = server.port
        with self.assertRaises(SpoolmanError) as ctx:
            Spoolman(f"http://127.0.0.1:{closed}").use(1, 2.5)
        self.assertTrue(ctx.exception.refused)

    def test_deeply_nested_json(self):
        with self.assertRaisesRegex(SpoolmanError, "didn't answer with JSON"):
            self.call(json_answer(b"[" * 200_000 + b"]" * 200_000))

    def test_answers_of_another_shape(self):
        filament = {"id": 1, "name": "Black"}
        shapes = [7, True, {"detail": "no"}, [1], [{"id": "x"}], [{"filament": filament}], [{"id": 1, "filament": [1]}]]
        shapes += [[{"id": 1}], [{"id": 1, "filament": {"name": "no id"}}], [{"id": 1, "filament": []}]]
        shapes += [
            [{"id": 1, "filament": {**filament, **wrong}}]
            for wrong in ({"vendor": "JAYO"}, {"vendor": []}, {"extra": [1]}, {"extra": 0}, {"name": 5}, {"name": 0})
        ]
        for shape in shapes:
            with self.subTest(shape=shape), self.assertRaisesRegex(SpoolmanError, "unexpected answer"):
                self.call(json_answer(json.dumps(shape).encode()))
        for shape in (7, [1], [{"name": "no key"}]):
            with self.subTest(fields=shape), self.assertRaisesRegex(SpoolmanError, "unexpected answer"):
                self.call(json_answer(json.dumps(shape).encode()), "fields")

    def test_an_empty_answer_is_not_an_empty_spool_list(self):
        # Taken for "no spools", it would remove every preset.
        with self.assertRaisesRegex(SpoolmanError, "unexpected answer"):
            self.call(json_answer(b""))

    def test_extra_fields_are_not_replaced_when_the_current_ones_are_unknown(self):
        for body in (b"", b"[]", b"{}", *(b'{"extra": %s}' % extra for extra in (b"5", b"0", b"null", b'""', b"[]"))):
            with self.subTest(body=body), RawServer(json_answer(body)) as server:
                with self.assertRaisesRegex(SpoolmanError, "unexpected answer"):
                    Spoolman(f"http://127.0.0.1:{server.port}").set_filament_extra(1, {"orca_x": "1"})
                self.assertEqual([r.split()[0] for r in server.requests], ["GET", "GET"])  # version, filament, no PATCH

    def test_merging_is_known_from_the_version(self):
        for version, merges in (
            ("0.23.1", False),
            ("0.25.0", False),
            ("0.26.0", True),
            ("0.27.1", True),
            ("1.0.0", True),
        ):
            with self.subTest(version=version):
                self.assertEqual(
                    self.call(json_answer(b'{"version": "%s"}' % version.encode()), "merges_extra"), merges
                )
        for answer in (
            b"",
            b"[]",
            b"{}",
            b'{"version": 1}',
            b'{"version": "dev"}',
            b'{"version": "%s.1.0"}' % (b"9" * 5000),
            b"<html>",
        ):
            with self.subTest(answer=answer):
                self.assertFalse(self.call(json_answer(answer), "merges_extra"))

    def test_the_version_is_asked_once(self):
        with RawServer(json_answer(b'{"version": "0.27.1"}')) as server:
            spoolman = Spoolman(f"http://127.0.0.1:{server.port}")
            for _ in range(2):
                spoolman.set_filament_extra(1, {"orca_x": "1"})
            self.assertEqual([r.split()[0] for r in server.requests], ["GET", "PATCH", "PATCH"])

    def test_numbers_no_weight_can_be_are_no_value(self):
        for number in (b"NaN", b"Infinity", b"-Infinity", b"1e999", b"9" * 400, b"9" * 5000):
            with self.subTest(number=number[:12]):
                body = b'[{"id": 1, "remaining_weight": %s, "filament": {"id": 2, "name": "Black"}}]' % number
                spools = self.call(json_answer(body))
                self.assertIsNone(spools[0]["remaining_weight"])
                self.assertEqual(spool_preset_name(spools[0]), "Black")

    def test_answer_size_is_limited(self):
        with mock.patch.object(spoolman_module, "MAX_ANSWER_BYTES", 10):
            self.assertEqual(self.call(json_answer(b"[        ]")), [])
            for answer in (json_answer(b"[         ]"), b"HTTP/1.1 200 OK\r\n\r\n" + b" " * 5000):
                with self.subTest(answer=answer[:40]), self.assertRaisesRegex(SpoolmanError, "too large"):
                    self.call(answer)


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
