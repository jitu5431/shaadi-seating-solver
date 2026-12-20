"""Contract tests: docs/api.md is what the frontend follows, so its examples must match the handlers.

Each example is a request block and a response block, marked in the Markdown with

    <!-- example: NAME request [setup=KIND:EVENT_ID] -->
    <!-- example: NAME response STATUS -->

The examples run in document order against one in-memory service, as one session.
Each response must have the documented status code and the same shape as the
documented response: the same keys, with values of the same JSON types (lists are
cut short in the docs, so every element is checked against the first one shown).
A few values must match exactly too, such as status, kind and error code. Execution
ids in later requests are swapped for the ones this run produced.

Setups: seed:ID loads the sample event as ID; small-hall:ID stores the sample with
only 10 tables (too few seats) as ID. access=sessions runs one example with the public
demo's access rules. A demo session's id (POST /sessions) is swapped like an execution id.
"""

import json
import re
from pathlib import Path
from typing import Any

import pytest

import dev_server
from shaadi import api, services
from shaadi.local_runner import LocalWorkflowRunner
from shaadi.memory_store import InMemoryStore
from shaadi.services import Services

# Uses a store, the workflow runners, AWS mocks or HTTP: run with -m integration.
pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs" / "api.md"
MARKER = re.compile(
    r"<!-- example: (?P<name>[\w-]+) (?P<part>request|response)(?: (?P<extra>[^>]*?))? -->\n"
    r"```\w*\n(?P<text>.*?)\n```",
    re.S,
)
# Maps whose keys depend on the data: guest ids, table loads.
DYNAMIC_KEYS = {"assignments", "occupancy"}
# Fields that are null until something happens, whatever the docs' first entry shows.
NULLABLE = {"tableId", "notice", "message"}
# Values that must be the same as documented, not only the same type.
EXACT = {"status", "kind", "code", "eventId", "version", "parentVersion", "from", "to", "seeded", "store", "workflow"}


def examples() -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    open_requests: dict[str, dict[str, Any]] = {}
    for m in MARKER.finditer(DOCS.read_text(encoding="utf-8")):
        if m["part"] == "request":
            assert m["name"] not in open_requests, f"two requests named {m['name']}"
            options = dict(token.split("=", 1) for token in (m["extra"] or "").split())
            open_requests[m["name"]] = {
                "name": m["name"],
                "request": m["text"],
                "setup": options.pop("setup", ""),
                "access": options.pop("access", "open"),
            }
            assert not options, f"{m['name']}: unknown options {options}"
        else:
            example = open_requests.pop(m["name"])
            example["status"] = int(m["extra"])
            example["response"] = json.loads(m["text"])
            found.append(example)
    assert not open_requests, f"requests without a response: {sorted(open_requests)}"
    return found


def parse_request(text: str) -> tuple[str, str, dict[str, str], bytes | None]:
    head, _, body = text.partition("\n\n")
    lines = head.splitlines()
    method, target = lines[0].split(" ", 1)
    headers = dict(line.split(": ", 1) for line in lines[1:])
    return method, target, headers, body.encode("utf-8") if body.strip() else None


def json_type(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, str):
        return "string"
    return type(value).__name__


def assert_same_shape(doc: Any, actual: Any, path: str = "$") -> None:
    if isinstance(doc, dict):
        assert isinstance(actual, dict), f"{path}: the docs show an object, the response has {actual!r}"
        if path.rsplit(".", 1)[-1] in DYNAMIC_KEYS:
            sample = next(iter(doc.values()), None)
            for key, value in actual.items():
                if sample is not None:
                    assert_same_shape(sample, value, f"{path}.{key}")
            return
        assert set(doc) == set(actual), (
            f"{path}: keys differ. Only in the docs: {sorted(set(doc) - set(actual))}; "
            f"only in the response: {sorted(set(actual) - set(doc))}"
        )
        for key, value in doc.items():
            if key in NULLABLE and (value is None or actual[key] is None):
                continue
            assert_same_shape(value, actual[key], f"{path}.{key}")
            if key in EXACT and not isinstance(value, (dict, list)):
                assert actual[key] == value, f"{path}.{key}: the docs show {value!r}, the response has {actual[key]!r}"
    elif isinstance(doc, list):
        assert isinstance(actual, list), f"{path}: the docs show a list, the response has {actual!r}"
        if doc:
            for i, item in enumerate(actual):
                assert_same_shape(doc[0], item, f"{path}[{i}]")
    else:
        assert json_type(doc) == json_type(actual), (
            f"{path}: the docs show a {json_type(doc)} ({doc!r}), the response has a {json_type(actual)} ({actual!r})"
        )


def setup(store: InMemoryStore, spec: str) -> None:
    if not spec:
        return
    kind, _, event_id = spec.partition(":")
    event = api.sample_event()
    if kind == "small-hall":
        event.tables = event.tables[:10]
    else:
        assert kind == "seed", f"unknown setup {spec!r}"
    store.replace_event(event_id, event)


@pytest.fixture()
def session():
    store = InMemoryStore()
    runner = LocalWorkflowRunner(store, processes=0, background=False, iterations_per_second=5_000)
    svc = Services(store, runner)
    services.use(svc)
    yield svc
    services.use(None)


def test_the_docs_have_examples_for_every_route():
    routes = set()
    for example in examples():
        method, target, _, _ = parse_request(example["request"])
        matched = dev_server.match_route(method, target.split("?")[0])
        assert matched, f"{example['name']}: {method} {target} is not a route"
        routes.add(matched[0])
    assert routes == set(api.ROUTES)


def test_the_docs_show_every_error_code_the_examples_need():
    codes = {e["response"]["error"]["code"] for e in examples() if "error" in e["response"] and len(e["response"]) == 1}
    assert {"invalid_request", "forbidden", "not_found", "conflict"} <= codes


def test_every_example_matches_the_handlers(session):
    ids: dict[str, str] = {}
    for example in examples():
        setup(session.store, example["setup"])
        session.access = example["access"]
        text = example["request"]
        for documented, real in ids.items():
            text = text.replace(documented, real)
        method, target, headers, body = parse_request(text)
        response = api.route(dev_server.build_event(method, target, headers, body), None)
        actual = json.loads(response["body"])
        assert response["statusCode"] == example["status"], f"{example['name']}: {actual}"
        documented_event = example["response"].get("eventId")
        if isinstance(documented_event, str) and documented_event.startswith("session-"):
            ids.setdefault(documented_event, actual["eventId"])
        documented_response = example["response"]
        for documented, real in ids.items():
            documented_response = json.loads(json.dumps(documented_response).replace(documented, real))
        try:
            assert_same_shape(documented_response, actual)
        except AssertionError as exc:
            raise AssertionError(f"example {example['name']!r}: {exc}") from None
        for key in ("executionId", "joinCode", "requestId"):
            documented_id = example["response"].get(key)
            if documented_id:
                ids[documented_id] = actual[key]


def test_the_shape_check_catches_differences():
    assert_same_shape({"a": 1, "b": [{"c": "x"}], "assignments": {"G1": "T1"}}, {"a": 2.5, "b": [], "assignments": {"G9": "T3"}})
    with pytest.raises(AssertionError, match="keys differ"):
        assert_same_shape({"a": 1}, {"a": 1, "extra": True})
    with pytest.raises(AssertionError, match=r"\$\.a: the docs show a number"):
        assert_same_shape({"a": 1}, {"a": "1"})
    with pytest.raises(AssertionError, match=r"\$\.b\[1\]"):
        assert_same_shape({"b": [{"c": 1}]}, {"b": [{"c": 1}, {"c": None}]})
    with pytest.raises(AssertionError, match="the docs show 'RUNNING'"):
        assert_same_shape({"status": "RUNNING"}, {"status": "FAILED"})
    with pytest.raises(AssertionError, match="the docs show a list"):
        assert_same_shape({"b": []}, {"b": {}})
    with pytest.raises(AssertionError, match="the docs show an object"):
        assert_same_shape({"b": {}}, {"b": []})
