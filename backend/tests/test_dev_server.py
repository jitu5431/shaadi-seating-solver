"""scripts/dev_server.py: request-to-event translation, a live server in a thread, and the script itself."""

import http.client
import json
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

import dev_server
from shaadi import services
from shaadi.local_runner import LocalWorkflowRunner
from shaadi.memory_store import InMemoryStore
from shaadi.services import Services

# Uses a store, the workflow runners, AWS mocks or HTTP: run with -m integration.
pytestmark = pytest.mark.integration

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "dev_server.py"
PYTHON = sys.executable


def test_every_api_route_is_matched_with_its_path_parameters():
    assert dev_server.match_route("GET", "/health") == ("GET /health", {})
    assert dev_server.match_route("POST", "/events/demo/seed") == ("POST /events/{eventId}/seed", {"eventId": "demo"})
    assert dev_server.match_route("GET", "/events/demo") == ("GET /events/{eventId}", {"eventId": "demo"})
    assert dev_server.match_route("GET", "/events/demo/plans/latest") == (
        "GET /events/{eventId}/plans/latest",
        {"eventId": "demo"},
    )
    assert dev_server.match_route("GET", "/executions/solve-1") == (
        "GET /executions/{executionId}",
        {"executionId": "solve-1"},
    )
    assert dev_server.match_route("GET", "/events/a%20b") == ("GET /events/{eventId}", {"eventId": "a b"})
    assert dev_server.match_route("DELETE", "/events/demo") is None
    assert dev_server.match_route("GET", "/events/demo/extra/bits") is None
    assert dev_server.match_route("POST", "/sessions") == ("POST /sessions", {})
    assert len(dev_server.ROUTES) == 18


def test_requests_become_api_gateway_v2_events():
    event = dev_server.build_event(
        "GET",
        "/events/demo/diff?from=1&to=2&to=3&empty=",
        {"Host": "localhost:8787", "User-Agent": "test", "X-Twice": "a"},
        None,
    )
    assert event["version"] == "2.0" and event["routeKey"] == "GET /events/{eventId}/diff"
    assert event["rawPath"] == "/events/demo/diff" and event["rawQueryString"] == "from=1&to=2&to=3&empty="
    assert event["queryStringParameters"] == {"from": "1", "to": "2,3", "empty": ""}
    assert event["pathParameters"] == {"eventId": "demo"}
    assert event["headers"] == {"host": "localhost:8787", "user-agent": "test", "x-twice": "a"}
    assert event["requestContext"]["http"]["method"] == "GET" and event["requestContext"]["stage"] == "$default"
    assert "body" not in event and event["isBase64Encoded"] is False

    text = dev_server.build_event("POST", "/events/demo/solve", {}, b'{"seed": 3}')
    assert text["body"] == '{"seed": 3}' and not text["isBase64Encoded"]
    binary = dev_server.build_event("POST", "/events/demo/solve", {}, b"\xff\x00")
    assert binary["body"] == "/wA=" and binary["isBase64Encoded"]
    assert dev_server.build_event("GET", "/nowhere", {}, None)["routeKey"] == "$default"


@pytest.fixture()
def server():
    store = InMemoryStore()
    runner = LocalWorkflowRunner(store, processes=0, background=True, iterations_per_second=20_000)
    services.use(Services(store, runner, cors_origin="http://localhost:5173"))
    httpd = dev_server.make_server("127.0.0.1", 0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield httpd.server_address[1]
    httpd.shutdown()
    httpd.server_close()
    runner.close()
    services.use(None)


def request(port, method, path, body=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    data = json.dumps(body).encode() if body is not None and not isinstance(body, bytes) else body
    conn.request(method, path, body=data, headers={"content-type": "application/json", **(headers or {})})
    response = conn.getresponse()
    raw = response.read()
    conn.close()
    return response.status, dict(response.getheaders()), json.loads(raw) if raw else None


def poll(port, execution_id, timeout=60.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        status, _, body = request(port, "GET", f"/executions/{execution_id}")
        assert status == 200
        if body["status"] != "RUNNING":
            return body
        time.sleep(0.05)
    raise AssertionError("the execution did not finish")


def test_the_full_flow_over_http(server):
    port = server
    status, headers, body = request(port, "GET", "/health")
    assert status == 200 and body["status"] == "ok"
    assert headers["access-control-allow-origin"] == "http://localhost:5173"
    assert headers["content-type"] == "application/json"

    assert request(port, "POST", "/events/demo/seed")[0] == 200
    status, _, event = request(port, "GET", "/events/demo")
    assert status == 200 and len(event["guests"]) == 400

    status, _, started = request(port, "POST", "/events/demo/solve", {"attempts": 2, "seconds": 0.5, "seed": 3})
    assert status == 202 and started["status"] == "RUNNING"
    assert poll(port, started["executionId"])["status"] == "SUCCEEDED"
    status, _, plan = request(port, "GET", "/events/demo/plans/latest")
    assert status == 200 and plan["version"] == 1

    rsvp = {"party": "Sharma family", "size": 3, "attempts": 1, "seconds": 0.5}
    status, _, started = request(port, "POST", "/events/demo/rsvp", rsvp)
    assert status == 202
    assert poll(port, started["executionId"])["status"] == "SUCCEEDED"
    status, _, diff = request(port, "GET", "/events/demo/diff?from=1&to=2")
    assert status == 200 and len(diff["diff"]["added"]) == 3


def test_preflight_unknown_routes_and_errors_over_http(server):
    port = server
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    conn.request("OPTIONS", "/events/demo/solve", headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "POST"})
    response = conn.getresponse()
    response.read()
    assert response.status == 204
    assert response.getheader("access-control-allow-methods") == "GET,POST,OPTIONS"
    assert response.getheader("access-control-allow-headers") == "content-type"
    conn.close()

    status, headers, body = request(port, "GET", "/nowhere")
    assert status == 404 and body["error"] == {"code": "not_found", "message": "There is no route GET /nowhere."}
    assert headers["access-control-allow-origin"] == "http://localhost:5173"
    assert request(port, "DELETE", "/events/demo")[0] == 404
    assert request(port, "PUT", "/events/demo")[0] == 404
    assert request(port, "PATCH", "/events/demo")[0] == 404

    status, _, body = request(port, "POST", "/events/demo/solve", b"{not json")
    assert status == 400 and body["error"]["code"] == "invalid_request"
    status, _, body = request(port, "POST", "/events/demo/solve", b"\xff\xfe")
    assert status == 400  # a binary body arrives base64-encoded, then fails as JSON


def test_oversized_and_unreadable_bodies_are_refused(server):
    port = server
    for length, expected in (("2000000", 413), ("lots", 400)):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        conn.putrequest("POST", "/events/demo/solve")
        conn.putheader("Content-Length", length)
        conn.endheaders()
        response = conn.getresponse()
        assert response.status == expected
        assert json.loads(response.read())["error"]["code"] in ("payload_too_large", "invalid_request")
        conn.close()


def test_create_tables_refuses_to_run_without_a_local_endpoint(capsys, monkeypatch):
    monkeypatch.delenv("AWS_ENDPOINT_URL", raising=False)
    assert dev_server.main(["--create-tables"]) == 2
    assert "DynamoDB Local" in capsys.readouterr().out


def test_the_script_serves_solves_and_stops_cleanly(tmp_path):
    env = {k: v for k, v in os.environ.items() if k not in ("STORE_BACKEND", "WORKFLOW_BACKEND")}
    env["PYTHONPATH"] = ""
    process = subprocess.Popen(
        [PYTHON, "-u", str(SCRIPT), "--port", "0", "--seed", "demo"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env=env,
        cwd=tmp_path,
    )
    try:
        port = None
        lines = []
        deadline = time.monotonic() + 30
        while port is None and time.monotonic() < deadline:
            line = process.stdout.readline()
            lines.append(line)
            if "API on http://" in line:
                port = int(line.split("http://", 1)[1].split(" ", 1)[0].rsplit(":", 1)[1])
        assert port, "".join(lines)
        assert any("Loaded the sample event as 'demo'" in line for line in lines)
        status, _, body = request(port, "GET", "/health")
        assert status == 200 and body["store"] == "memory" and body["workflow"] == "local"
        status, _, started = request(port, "POST", "/events/demo/solve", {"attempts": 2, "seconds": 0.5, "seed": 1})
        assert status == 202
        done = poll(port, started["executionId"])
        assert done["status"] == "SUCCEEDED", done["error"]  # the attempts ran in spawned worker processes
    finally:
        process.send_signal(signal.SIGINT)
        try:
            process.wait(timeout=20)
        except subprocess.TimeoutExpired:
            process.kill()
            raise
    assert process.returncode == 0


# ---- throttling ----


def test_the_rate_limiter_is_a_token_bucket_per_key():
    now = [0.0]
    limiter = dev_server.RateLimiter(1.0, 2, clock=lambda: now[0])
    assert limiter.take("a") == 0 and limiter.take("a") == 0  # a burst of 2
    assert limiter.take("a") == pytest.approx(1.0)  # then one a second
    assert limiter.take("b") == 0  # every client has its own bucket
    now[0] = 1.0
    assert limiter.take("a") == 0
    assert limiter.take("a") == pytest.approx(1.0)


def test_the_rate_limiter_forgets_idle_clients_and_stays_small():
    now = [0.0]
    limiter = dev_server.RateLimiter(1.0, 2, max_keys=3, clock=lambda: now[0])
    for key in "abcdefg":
        limiter.take(key)
    assert len(limiter) == 3  # the least recently used are dropped
    now[0] = 10.0  # long enough for every bucket to be full again: nothing to remember
    limiter.take("z")
    assert len(limiter) == 1


def test_limits_on_the_command_line():
    assert dev_server.parse_limit("1/2") == (1.0, 2)
    assert dev_server.parse_limit("0.5/1") == (0.5, 1)
    assert dev_server.parse_limit("off") is None
    for bad in ("1", "0/2", "1/0", "x/y", "nan/2"):
        with pytest.raises(Exception):
            dev_server.parse_limit(bad)


@pytest.fixture()
def limits():
    saved = dict(dev_server.LIMITERS)
    dev_server.LIMITERS.update(write=dev_server.RateLimiter(1.0, 2), read=dev_server.RateLimiter(1.0, 1))
    yield
    dev_server.LIMITERS.update(saved)


def test_writes_are_throttled_with_429_and_retry_after_but_polling_never(server, limits):
    port = server
    statuses = [request(port, "POST", "/sessions")[0] for _ in range(3)]
    assert statuses == [201, 201, 429]
    status, headers, body = request(port, "POST", "/events/demo/seed")
    assert status == 429 and body["error"]["code"] == "rate_limited"
    assert headers["retry-after"] == "1"
    assert body["error"]["message"] == "Too many requests: wait 1 second before trying again."
    assert headers["access-control-allow-origin"] == "http://localhost:5173"  # the browser can read the 429
    # Polling an execution is never throttled, even with the read limit at 1 a second.
    for _ in range(5):
        assert request(port, "GET", "/executions/solve-" + "0" * 32)[0] == 404
    assert request(port, "GET", "/health")[0] == 200
    assert request(port, "GET", "/health")[0] == 429


def test_a_browser_from_another_origin_gets_no_cors_headers(server):
    status, headers, _ = request(server, "GET", "/health", headers={"Origin": "https://evil.example"})
    assert status == 200 and "access-control-allow-origin" not in headers
    status, headers, _ = request(server, "GET", "/health", headers={"Origin": "http://localhost:5173"})
    assert headers["access-control-allow-origin"] == "http://localhost:5173"
