"""Local dev server for the Shaadi Seating Solver API. Standard library only.

It turns each HTTP request into an API Gateway HTTP API (payload format 2.0) event,
calls the same Lambda handlers that run on AWS (shaadi.api), and sends their
responses back, with CORS, so the frontend can run against it without AWS:

    backend/.venv/bin/python scripts/dev_server.py --seed demo
    curl http://localhost:8787/health

By default the data lives in memory (gone when the server stops) and the
workflows run on this machine: STORE_BACKEND=memory, WORKFLOW_BACKEND=local.
To keep the data in DynamoDB Local instead:

    docker run --rm -p 8000:8000 amazon/dynamodb-local
    STORE_BACKEND=dynamodb AWS_ENDPOINT_URL=http://localhost:8000 \\
        backend/.venv/bin/python scripts/dev_server.py --create-tables --seed demo

Like API Gateway, it answers CORS preflight (OPTIONS) requests itself, and routes
that do not exist get a 404.
"""

from __future__ import annotations

import argparse
import base64
import logging
import re
import sys
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, unquote, urlsplit

try:
    from shaadi import api, services
except ImportError:  # not installed in this Python: use the source tree
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend" / "src"))
    from shaadi import api, services

LOG = logging.getLogger("dev_server")

DEFAULT_PORT = 8787
# API Gateway accepts up to 10 MB; the handlers refuse more than 16 KB themselves.
MAX_BODY_BYTES = 1024 * 1024


def compile_routes(route_keys: list[str]) -> list[tuple[str, str, re.Pattern[str]]]:
    """(route key, method, path pattern) for keys like "GET /events/{eventId}"."""
    routes = []
    for key in route_keys:
        method, template = key.split(" ", 1)
        pattern = re.sub(r"\\\{(\w+)\\\}", r"(?P<\1>[^/]+)", re.escape(template))
        routes.append((key, method, re.compile(f"^{pattern}$")))
    return routes


ROUTES = compile_routes(list(api.ROUTES))


def match_route(method: str, path: str) -> tuple[str, dict[str, str]] | None:
    """The route key and path parameters for a request, or None."""
    for key, route_method, pattern in ROUTES:
        found = pattern.match(path)
        if found and route_method == method:
            return key, {k: unquote(v) for k, v in found.groupdict().items()}
    return None


def build_event(
    method: str, target: str, headers: Mapping[str, str], body: bytes | None, source_ip: str = "127.0.0.1"
) -> dict[str, Any]:
    """The API Gateway HTTP API (payload 2.0) event for a request. ``target`` is the
    path with its query string. An unknown route gets the route key "$default"."""
    url = urlsplit(target)
    path = url.path or "/"
    matched = match_route(method, path)
    route_key, params = matched if matched else ("$default", {})
    lowered: dict[str, str] = {}
    for name, value in headers.items():
        name = name.lower()
        lowered[name] = f"{lowered[name]},{value}" if name in lowered else value
    query: dict[str, str] = {}
    for name, value in parse_qsl(url.query, keep_blank_values=True):
        query[name] = f"{query[name]},{value}" if name in query else value  # as API Gateway joins repeats
    now = datetime.now(UTC)
    event: dict[str, Any] = {
        "version": "2.0",
        "routeKey": route_key,
        "rawPath": path,
        "rawQueryString": url.query,
        "headers": lowered,
        "requestContext": {
            "accountId": "local",
            "apiId": "local",
            "domainName": lowered.get("host", "localhost"),
            "domainPrefix": "local",
            "http": {
                "method": method,
                "path": path,
                "protocol": "HTTP/1.1",
                "sourceIp": source_ip,
                "userAgent": lowered.get("user-agent", ""),
            },
            "requestId": uuid.uuid4().hex,
            "routeKey": route_key,
            "stage": "$default",
            "time": now.strftime("%d/%b/%Y:%H:%M:%S +0000"),
            "timeEpoch": int(now.timestamp() * 1000),
        },
        "isBase64Encoded": False,
    }
    if query:
        event["queryStringParameters"] = query
    if params:
        event["pathParameters"] = params
    if body:
        try:
            event["body"] = body.decode("utf-8")
        except UnicodeDecodeError:
            event["body"] = base64.b64encode(body).decode("ascii")
            event["isBase64Encoded"] = True
    return event


class LambdaContext:
    """The few context fields a Lambda handler might read."""

    function_name = "shaadi-dev-server"
    memory_limit_in_mb = 0

    def __init__(self) -> None:
        self.aws_request_id = uuid.uuid4().hex

    @staticmethod
    def get_remaining_time_in_millis() -> int:
        return 29_000


class Handler(BaseHTTPRequestHandler):
    server_version = "ShaadiDevServer/1.0"
    protocol_version = "HTTP/1.1"

    def do_GET(self) -> None:
        self._handle()

    def do_POST(self) -> None:
        self._handle()

    def do_PUT(self) -> None:
        self._handle()

    def do_PATCH(self) -> None:
        self._handle()

    def do_DELETE(self) -> None:
        self._handle()

    def do_OPTIONS(self) -> None:
        """CORS preflight, answered here as API Gateway answers it."""
        self.send_response(204)
        for name, value in api.cors_headers(self._origin()).items():
            self.send_header(name, value)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _origin(self) -> str:
        try:
            return services.get().cors_origin
        except Exception:
            return "*"

    def _handle(self) -> None:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if length < 0 or length > MAX_BODY_BYTES:
            self.close_connection = True
            message = "The request body is too large." if length > 0 else "Content-Length is not a valid number."
            code = "payload_too_large" if length > 0 else "invalid_request"
            self._send(api.error(413 if length > 0 else 400, code, message, self._origin()))
            return
        body = self.rfile.read(length) if length else None
        event = build_event(self.command, self.path, dict(self.headers.items()), body, self.client_address[0])
        if event["routeKey"] == "$default":
            path = event["rawPath"]
            response = api.error(404, "not_found", f"There is no route {self.command} {path}.", self._origin())
        else:
            response = api.route(event, LambdaContext())
        self._send(response)

    def _send(self, response: Mapping[str, Any]) -> None:
        text = response.get("body") or ""
        data = base64.b64decode(text) if response.get("isBase64Encoded") else text.encode("utf-8")
        self.send_response(int(response["statusCode"]))
        for name, value in (response.get("headers") or {}).items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, format: str, *args: Any) -> None:
        LOG.info("%s %s", self.address_string(), format % args)


def make_server(host: str = "127.0.0.1", port: int = DEFAULT_PORT) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    return server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the Shaadi Seating Solver API on this machine.")
    parser.add_argument("--host", default="127.0.0.1", help="address to listen on (default 127.0.0.1)")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"port (default {DEFAULT_PORT})")
    parser.add_argument("--seed", metavar="EVENT_ID", help="load the sample event under this id first, e.g. demo")
    parser.add_argument(
        "--create-tables",
        action="store_true",
        help="create the DynamoDB tables first, in DynamoDB Local (needs AWS_ENDPOINT_URL)",
    )
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    if args.create_tables:
        from shaadi.dynamo_store import create_tables, endpoint_url

        if not endpoint_url():
            print("--create-tables only works with DynamoDB Local: set AWS_ENDPOINT_URL, e.g. http://localhost:8000.")
            return 2
        try:
            print("Created tables:", ", ".join(create_tables()))
        except Exception as exc:  # most often: they exist already
            print(f"Could not create the tables ({exc}); using them as they are.")

    svc = services.get()
    if args.seed:
        svc.store.replace_event(args.seed, api.sample_event())
        print(f"Loaded the sample event as {args.seed!r}.")

    server = make_server(args.host, args.port)
    host, port = server.server_address[:2]
    print(f"Shaadi Seating Solver API on http://{host}:{port} (store: {svc.store_backend}, workflows: {svc.runner.name})")
    print("Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        close = getattr(svc.runner, "close", None)
        if close is not None:
            close()
    return 0


if __name__ == "__main__":  # also keeps the solver's worker processes from starting a server
    raise SystemExit(main())
