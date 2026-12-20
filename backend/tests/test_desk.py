"""The seating desk: venue, guests, groups, priority, freed seats and notifications.

Every API test runs on both stores: in memory and on DynamoDB (moto).
"""

import json
from typing import Any

import pytest

import dev_server
from shaadi import api, desk, services
from shaadi.dynamo_store import dynamo_store
from shaadi.local_runner import LocalWorkflowRunner
from shaadi.memory_store import InMemoryStore
from shaadi.models import Event, Guest, Table
from shaadi.notify import NoNotifier, SesNotifier, from_env
from shaadi.ports import ConflictError
from shaadi.services import Services

pytestmark = pytest.mark.integration


class Outbox:
    def __init__(self) -> None:
        self.mail: list[tuple[str, str, str]] = []
        self.answer = "sent"

    def send(self, to: str, subject: str, text: str) -> str:
        self.mail.append((to, subject, text))
        return self.answer


@pytest.fixture(params=["memory", "dynamodb"])
def svc(request):
    store = InMemoryStore() if request.param == "memory" else dynamo_store(request.getfixturevalue("dynamodb"))
    runner = LocalWorkflowRunner(store, processes=0, background=False, iterations_per_second=2_000)
    made = Services(store, runner, access="sessions", notifier=Outbox())
    services.use(made)
    yield made
    services.use(None)


def send(method: str, path: str, body: Any = None) -> tuple[int, Any]:
    data = None if body is None else json.dumps(body).encode()
    response = api.route(dev_server.build_event(method, path, {}, data), None)
    return response["statusCode"], json.loads(response["body"])


def ok(method: str, path: str, body: Any = None) -> Any:
    status, answer = send(method, path, body)
    assert status in (200, 201, 202), answer
    return answer


def table(tid: str, seats: int, x: float = 10, **extra: Any) -> dict[str, Any]:
    return {"id": tid, "type": "table", "x": x, "y": 10, "w": 8, "h": 8, "seats": seats, "shape": "round", **extra}


def venue(*floors: tuple[bool, list[dict[str, Any]]]) -> dict[str, Any]:
    return {"floors": [{"name": f"Floor {i}", "stepFree": s, "items": items} for i, (s, items) in enumerate(floors)]}


FOOD = {"id": "F1", "type": "food", "x": 60, "y": 10, "w": 30, "h": 20, "label": "Dinner"}


def wedding(*floors: tuple[bool, list[dict[str, Any]]]) -> dict[str, Any]:
    return ok("POST", "/weddings", {"name": "Asha and Ravi", "venue": venue(*floors)})


def person(name: str, age: int = 30, group: str = "", wheelchair: bool = False) -> dict[str, Any]:
    return {"name": name, "age": age, "group": group, "wheelchair": wheelchair}


def arranged(*floors: tuple[bool, list[dict[str, Any]]], guests: list[dict[str, Any]]) -> dict[str, Any]:
    board = wedding(*floors)
    path = f"/events/{board['eventId']}"
    ok("POST", f"{path}/guests", {"guests": guests})
    run = ok("POST", f"{path}/solve", {"attempts": 1, "seconds": 0.2, "keepGroups": True})
    assert ok("GET", f"/executions/{run['executionId']}")["status"] == "SUCCEEDED"
    return ok("GET", f"{path}/board")


def ask(board: dict[str, Any], name: str, age: int, group: str = "", **extra: Any) -> str:
    body = {"name": name, "age": age, "group": group, "email": f"{name.split()[0].lower()}@example.com", **extra}
    return ok("POST", f"/join/{board['joinCode']}", body)["requestId"]


def free(board: dict[str, Any], name: str) -> dict[str, Any]:
    gid = next(g["id"] for g in board["guests"] if g["name"] == name)
    return ok("POST", f"/events/{board['eventId']}/seats/free", {"guestId": gid})


def names_at(board: dict[str, Any], tid: str) -> set[str]:
    return {g["name"] for g in board["guests"] if board["assignments"][g["id"]] == tid}


# ---- venue and guests ----


def test_a_venue_with_floors_and_an_eating_area_is_kept_as_drawn(svc):
    board = wedding((True, [table("T1", 8), FOOD]), (False, [table("T2", 4, elders=True)]))
    assert [f["stepFree"] for f in board["venue"]["floors"]] == [True, False]
    assert board["venue"]["floors"][0]["items"][1] == FOOD
    assert board["seats"] == {"total": 12, "used": 0} and board["assignments"] is None
    tables = svc.store.load_event(board["eventId"]).tables
    assert [(t.accessible, t.zone) for t in tables] == [(True, "normal"), (False, "warm")]
    assert tables[1].x - tables[0].x == desk.FLOOR_OFFSET


@pytest.mark.parametrize(
    "bad",
    [
        {"floors": []},
        venue((True, [])),
        venue((True, [FOOD])),
        venue((True, [table("T1", 8), table("T1", 8)])),
        venue((True, [table("T1", 0)])),
        venue((True, [table("T1", 8, x=101)])),
        venue((True, [table("T1", 8, label="http://spam")])),
        venue((True, [{**table("T1", 8), "colour": "red"}])),
        venue((True, [{**table("T1", 8), "type": "pool"}])),
        venue((True, [{**table("T1", 8), "shape": "star"}])),
        {"floors": [{"name": "F", "stepFree": "yes", "items": [table("T1", 8)]}]},
    ],
)
def test_a_bad_venue_is_refused(svc, bad):
    assert send("POST", "/weddings", {"name": "X", "venue": bad})[0] == 400


def test_saving_keeps_the_seating_while_it_fits_and_drops_it_when_not(svc):
    board = arranged((True, [table("T1", 4), table("T2", 4, x=40)]), guests=[person("A", group="One"), person("B", group="One")])
    path, before = f"/events/{board['eventId']}", board["assignments"]
    moved = ok("POST", f"{path}/venue", {"venue": venue((True, [table("T1", 4, x=90), table("T2", 4, x=40)]))})
    assert moved["assignments"] == before
    renamed = ok("POST", f"{path}/guests", {"guests": [{**g, "name": g["name"] + "2"} for g in moved["guests"]]})
    assert renamed["assignments"] == before
    more = ok("POST", f"{path}/guests", {"guests": [*renamed["guests"], person("C")]})
    assert more["assignments"] is None and len(more["guests"]) == 3


def test_group_names_differing_only_in_case_are_one_group(svc):
    board = wedding((True, [table("T1", 4)]))
    saved = ok("POST", f"/events/{board['eventId']}/guests", {"guests": [person("A", group="Sharma"), person("B", group="sharma"), person("C")]})
    assert [g["group"] for g in saved["guests"]] == ["Sharma", "Sharma", ""]


@pytest.mark.parametrize("bad", [{"name": ""}, {"name": "A", "age": 130}, {"name": "A", "age": 3, "id": "Wabc"}, {"name": "A", "age": 3, "x": 1}])
def test_a_bad_guest_is_refused(svc, bad):
    board = wedding((True, [table("T1", 4)]))
    assert send("POST", f"/events/{board['eventId']}/guests", {"guests": [bad]})[0] == 400


def test_grandparents_stay_with_their_family_even_if_the_elders_table_is_elsewhere(svc):
    guests = [person(n, a, g) for g in ("Rao", "Iyer", "Das") for n, a in ((f"Nani {g}", 88), (f"Maa {g}", 50), (f"Beta {g}", 20))]
    board = arranged((True, [table("T1", 4, elders=True), *(table(f"T{i}", 4, x=20 * i) for i in (2, 3, 4))]), guests=guests)
    for group in ("Rao", "Iyer", "Das"):
        assert len({board["assignments"][g["id"]] for g in board["guests"] if g["group"] == group}) == 1
    path = f"/events/{board['eventId']}/solve"
    assert send("POST", path, {"keepGroups": "yes"})[0] == 400


# ---- groups and priority ----


def test_who_they_came_with_is_matched_to_a_group():
    event = Event(
        guests=[
            Guest("G1", "Anil Sharma", "Sharma family", 40),
            Guest("G2", "Sunita Verma", "Verma, Delhi", 40),
            Guest("G3", "Ravi Rao", "solo:G3", 40),
        ]
    )
    assert desk.match_group(event, "sharma") == "Sharma family"
    assert desk.match_group(event, "The Sharma Parivar") == "Sharma family"
    assert desk.match_group(event, "ANIL sharma") == "Sharma family"
    assert desk.match_group(event, "verma") == "Verma, Delhi"
    assert desk.match_group(event, "Ravi Rao") == "solo:G3"
    assert desk.match_group(event, "Gupta") is None and desk.match_group(event, "!!") is None
    event.guests.append(Guest("G4", "Dev Verma", "Verma, Pune", 40))
    assert desk.match_group(event, "verma") is None  # ambiguous: never guess


def test_the_line_goes_by_age_wheelchair_group_then_time(svc):
    board = arranged((True, [table("T1", 4)]), guests=[person("A", group="Sharma family"), person("B", group="Sharma family")])
    ask(board, "Young", 20)
    ask(board, "Old", 80)
    ask(board, "Kin", 40, "sharma")
    ask(board, "Chair", 45, wheelchair=True)
    line = ok("GET", f"/events/{board['eventId']}/board")["requests"]
    assert [(r["name"], r["points"]) for r in line] == [("Old", 80), ("Chair", 75), ("Kin", 65), ("Young", 20)]
    assert line[2]["why"] == ["Age 40", "Group is already seated"] and line[2]["groupFound"]


def test_ties_go_to_whoever_asked_first():
    asked = [
        {"id": i, "name": i, "age": 30, "group": "", "wheelchair": False, "createdAt": at}
        for i, at in (("b", "2026-12-20T10:00:01Z"), ("a", "2026-12-20T10:00:02Z"))
    ]
    assert [r["id"] for r, _, _ in desk.rank(Event(), {}, asked)] == ["b", "a"]


# ---- freed seats ----


def test_a_freed_seat_goes_to_the_first_in_line_who_is_emailed(svc):
    board = arranged((True, [table("T1", 2)]), guests=[person("A"), person("B")])
    ask(board, "Young", 20)
    old = ask(board, "Old", 80)
    after = free(board, "A")
    assert names_at(after, "T1") == {"B", "Old"}
    assert after["filled"] == [{"name": "Old", "tableId": "T1", "why": ["Age 80"], "notice": "sent"}]
    assert svc.notifier.mail == [
        ("old@example.com", "Your seat at Asha and Ravi", "Hello Old, your seat at Asha and Ravi is confirmed: Table 1, Floor 0.")
    ]
    assert [(r["name"], r["status"]) for r in after["requests"]] == [("Young", "waiting"), ("Old", "seated")]
    assert ok("GET", f"/join/{board['joinCode']}/{old}") == {"name": "Old", "status": "seated", "table": "Table 1", "floor": "Floor 0"}


def test_the_group_at_that_table_counts_for_a_freed_seat(svc):
    guests = [person("A", group="Sharma"), person("B", group="Sharma"), person("C", group="Rao"), person("D", group="Rao")]
    board = arranged((True, [table("T1", 2), table("T2", 2, x=50)]), guests=guests)
    ask(board, "Older", 50)
    ask(board, "Kin", 35, "Rao")
    assert free(board, "A")["filled"][0]["name"] == "Older"  # Kin's family is at the other table
    assert free(ok("GET", f"/events/{board['eventId']}/board"), "C")["filled"][0]["name"] == "Kin"


def test_someone_who_does_not_fit_is_passed_over_and_keeps_their_place(svc):
    board = arranged((False, [table("T1", 2)]), guests=[person("A"), person("B")])
    ask(board, "Chair", 90, wheelchair=True)
    ask(board, "Young", 20)
    after = free(board, "A")
    assert after["filled"][0]["name"] == "Young"
    assert after["requests"][0]["name"] == "Chair"


def test_a_wheelchair_place_can_seat_two_people(svc):
    board = arranged((True, [table("T1", 3)]), guests=[person("A"), person("W", wheelchair=True)])
    ask(board, "P", 30)
    ask(board, "Q", 40)
    assert [f["name"] for f in free(board, "W")["filled"]] == ["Q", "P"]


def test_a_freed_request_guest_does_not_rejoin_the_line(svc):
    board = arranged((True, [table("T1", 2)]), guests=[person("A"), person("B")])
    ask(board, "Old", 80)
    after = free(free(board, "A"), "Old")
    assert after["requests"] == [] and after["filled"] == [] and len(after["guests"]) == 1


def test_everyone_can_leave(svc):
    after = free(arranged((True, [table("T1", 2)]), guests=[person("A")]), "A")
    assert after["guests"] == [] and after["seats"] == {"total": 2, "used": 0}


# ---- giving a seat, telling people ----


def act(board: dict[str, Any], request_id: str, action: str) -> tuple[int, Any]:
    return send("POST", f"/events/{board['eventId']}/requests/{request_id}", {"action": action})


def test_give_a_seat_beside_their_group_then_tell_them_again(svc):
    guests = [person("A", group="Sharma"), person("B", group="Rao")]
    board = arranged((True, [table("T1", 3), table("T2", 3, x=50)]), guests=guests)
    kin = ask(board, "Kin", 30, "Rao")
    svc.notifier.answer = "failed"
    status, after = act(board, kin, "seat")
    assert status == 200 and "Kin" in names_at(after, after["assignments"][board["guests"][1]["id"]])
    assert after["requests"][0]["notice"]["status"] == "failed"  # the seat stays even if the email failed
    svc.notifier.answer = "sent"
    assert act(board, kin, "notify")[1]["requests"][0]["notice"]["status"] == "sent"
    assert act(board, kin, "notify")[0] == 200
    assert act(board, kin, "notify")[0] == 409  # no more than three emails
    assert act(board, kin, "seat")[0] == 409 and act(board, kin, "remove")[0] == 409
    assert len(svc.notifier.mail) == 3


def test_elders_tables_are_left_for_elders():
    event = Event(tables=[Table("T1", 4, "warm"), Table("T2", 4)])
    assert desk.best_table(event, {}, Guest("G1", "Old", "p", 80)) == "T1"
    assert desk.best_table(event, {}, Guest("G2", "Young", "q", 30)) == "T2"


def test_refusals(svc):
    board = wedding((False, [table("T1", 1)]))
    rid = ask(board, "Chair", 50, wheelchair=True)
    assert act(board, rid, "seat")[0] == 409  # nothing arranged yet
    assert act(board, rid, "dance")[0] == 400
    assert act(board, "nobody", "seat")[0] == 404
    assert act(board, rid, "remove")[1]["requests"] == []
    full = arranged((False, [table("T1", 1)]), guests=[person("A")])
    status, answer = act(full, ask(full, "B", 30), "seat")
    assert status == 409 and "no free seat" in answer["error"]["message"]
    assert send("POST", f"/events/{full['eventId']}/seats/free", {"guestId": "G0"})[0] == 404


def test_only_phone_numbers_mean_no_email(svc):
    board = arranged((True, [table("T1", 2)]), guests=[person("A")])
    rid = ok("POST", f"/join/{board['joinCode']}", {"name": "P", "age": 30, "phone": "098765 43210"})["requestId"]
    row = act(board, rid, "seat")[1]["requests"][0]
    assert row["phone"] == "919876543210" and row["notice"]["status"] == "no_email" and svc.notifier.mail == []


# ---- the public link ----


def test_the_join_code_gives_no_access_to_the_wedding(svc):
    board = wedding((True, [table("T1", 2)]))
    assert ok("GET", f"/join/{board['joinCode']}") == {"name": "Asha and Ravi"}
    assert send("GET", f"/events/{board['joinCode']}/board")[0] == 404
    assert send("GET", f"/events/join-{board['joinCode']}/board")[0] == 404
    assert send("GET", "/join/0000000000000000")[0] == 404
    assert send("POST", "/events/demo/venue", {"venue": venue((True, [table("T1", 2)]))})[0] == 403


@pytest.mark.parametrize(
    "change",
    [{"email": ""}, {"email": "a@b"}, {"email": "a@b.com\nBcc: c@d.com"}, {"name": "visit www.x.com/y"}, {"age": -1}, {"phone": "12"}],
)
def test_a_bad_request_is_refused(svc, change):
    board = wedding((True, [table("T1", 2)]))
    body = {"name": "A", "age": 30, "email": "a@example.com", **change}
    assert send("POST", f"/join/{board['joinCode']}", body)[0] == 400


# ---- storage and email adapters ----


def test_two_changes_to_one_plan_version_conflict(svc):
    board = arranged((True, [table("T1", 3)]), guests=[person("A"), person("B")])
    event_id, (a, b) = board["eventId"], [g["id"] for g in board["guests"]]
    base = svc.store.latest_plan(event_id)["version"]
    record = {"parentVersion": base, "assignments": {b: "T1"}}
    svc.store.save_plan(event_id, record, version=base + 1, removed_guests=[a])
    with pytest.raises(ConflictError):
        svc.store.save_plan(event_id, {**record, "assignments": {}}, version=base + 1, removed_guests=[b])
    with pytest.raises(ConflictError):
        svc.store.save_plan(event_id, record, version=base + 2, removed_guests=[a])
    assert [g.id for g in svc.store.load_event(event_id).guests] == [b]


def test_email_goes_through_ses_only_when_set_up():
    from botocore.exceptions import ClientError

    assert isinstance(from_env({}), NoNotifier) and from_env({}).send("a@b.com", "s", "t") == "off"
    sender = from_env({"MAIL_FROM": "hosts@example.com"})
    assert isinstance(sender, SesNotifier)

    class Client:
        fail = False

        def send_email(self, **kwargs: Any) -> None:
            self.sent = kwargs
            if self.fail:
                raise ClientError({"Error": {"Code": "MessageRejected", "Message": "a@b.com is not verified"}}, "SendEmail")

    client = Client()
    notifier = SesNotifier("hosts@example.com", client)
    assert notifier.send("a@b.com", "s", "t") == "sent"
    assert client.sent["FromEmailAddress"] == "hosts@example.com" and client.sent["Destination"] == {"ToAddresses": ["a@b.com"]}
    client.fail = True
    assert notifier.send("a@b.com", "s", "t") == "failed"


# ---- too few seats: some people stand ----


def standing_board(guests: list[dict[str, Any]], *floors: tuple[bool, list[dict[str, Any]]]) -> dict[str, Any]:
    board = wedding(*floors)
    path = f"/events/{board['eventId']}"
    ok("POST", f"{path}/guests", {"guests": guests})
    run = ok("POST", f"{path}/solve", {"attempts": 1, "seconds": 0.2, "keepGroups": True, "allowStanding": True})
    assert ok("GET", f"/executions/{run['executionId']}")["status"] == "SUCCEEDED"
    return ok("GET", f"{path}/board")


def test_too_few_seats_without_standing_still_fails_and_says_why(svc):
    board = wedding((True, [table("T1", 2)]))
    path = f"/events/{board['eventId']}"
    ok("POST", f"{path}/guests", {"guests": [person("A"), person("B"), person("C")]})
    run = ok("POST", f"{path}/solve", {"attempts": 1, "seconds": 0.2, "keepGroups": True})
    done = ok("GET", f"/executions/{run['executionId']}")
    assert done["status"] == "FAILED" and "Not enough seats" in done["error"]


def test_with_too_few_seats_elders_and_wheelchair_users_sit_and_the_youngest_stand(svc):
    guests = [
        person("Dadi", 82, "Sharma"),
        person("Kid", 8, "Sharma"),
        person("Mama", 40, "Sharma"),
        person("Chair", 35, "Verma", wheelchair=True),
        person("Teen", 15, "Verma"),
        person("Solo", 25),
    ]
    # 4 seats: the wheelchair takes 2, Dadi 1; the Sharmas' last seat goes to Mama, not Kid.
    board = standing_board(guests, (True, [table("T1", 2), table("T2", 2, x=30)]))
    seated = {g["name"] for g in board["guests"] if g["id"] in board["assignments"]}
    standing = {s["name"] for s in board["standing"]}
    assert seated == {"Dadi", "Chair", "Mama"}
    assert standing == {"Kid", "Teen", "Solo"}
    assert board["seats"] == {"total": 4, "used": 4}
    assert all(s["points"] >= 0 and s["why"] for s in board["standing"])


def test_a_freed_seat_goes_to_a_standing_guest_when_they_rank_first(svc):
    guests = [person("A", 30), person("B", 30), person("Nani", 75), person("Late", 20)]
    board = standing_board(guests, (True, [table("T1", 3)]))
    assert [s["name"] for s in board["standing"]] == ["Late"]
    ask(board, "Asker", 19)  # outranked by the standing guest (20 points, invited first)
    after = free(board, "A")
    assert after["filled"] == [{"name": "Late", "tableId": "T1", "why": ["Age 20"], "notice": "standing"}]
    assert after["standing"] == []
    assert {g["name"] for g in after["guests"] if after["assignments"].get(g["id"]) == "T1"} == {"B", "Nani", "Late"}
    assert [(r["name"], r["status"]) for r in after["requests"]] == [("Asker", "waiting")]
    assert svc.notifier.mail == []  # standing guests are at the venue: no email


def test_a_request_that_outranks_the_standing_guests_gets_the_seat(svc):
    board = standing_board([person("A", 30), person("B", 30), person("Late", 20)], (True, [table("T1", 2)]))
    ask(board, "Old", 80)
    after = free(board, "A")
    assert [f["name"] for f in after["filled"]] == ["Old"]
    assert [s["name"] for s in after["standing"]] == ["Late"]


def test_a_standing_guest_has_no_seat_to_free(svc):
    board = standing_board([person("A"), person("B")], (True, [table("T1", 1)]))
    who = board["standing"][0]["id"]
    status, answer = send("POST", f"/events/{board['eventId']}/seats/free", {"guestId": who})
    assert status == 404 and "standing" in answer["error"]["message"]


def test_choose_standing_is_deterministic_and_empty_when_everyone_fits():
    tables = [Table("T1", 4)]
    fits = Event([Guest("G1", "A", "P1", 30), Guest("G2", "B", "P1", 30)], tables)
    assert desk.choose_standing(fits) == []
    crowded = Event([Guest(f"G{i}", f"N{i}", f"P{i % 2}", 20 + i) for i in range(7)], tables)
    first = desk.choose_standing(crowded)
    assert first == desk.choose_standing(crowded) and len(first) == 3
