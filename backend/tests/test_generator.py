from collections import Counter

import pytest

import generate_sample_event as gen
from shaadi.models import load_event
from shaadi.validation import check_feasibility


@pytest.fixture(scope="module")
def event():
    return gen.generate_event()


def test_guest_and_party_counts(event):
    assert len(event.guests) == 400
    assert len(event.parties()) == 110
    assert len({g.id for g in event.guests}) == 400


def test_table_layout(event):
    assert len(event.tables) == 46
    assert all(t.capacity == 10 for t in event.tables)
    assert event.total_seats == 460
    assert Counter(t.zone for t in event.tables) == {"warm": 6, "normal": 32, "draughty": 8}


def test_five_accessible_tables_two_warm_none_draughty(event):
    accessible = [t for t in event.tables if t.accessible]
    assert [t.id for t in accessible] == ["T01", "T02", "T07", "T15", "T23"]
    assert Counter(t.zone for t in accessible) == {"warm": 2, "normal": 3}
    t02 = event.table_by_id()["T02"]
    assert (t02.x, t02.y, t02.zone, t02.accessible) == (20.0, 12.0, "warm", True)


def test_every_accessible_table_is_beside_the_step_free_route(event):
    assert gen.STEP_FREE_ROUTE[0] == gen.MAIN_ENTRANCE
    for t in event.tables:
        if t.accessible:
            assert gen.distance_to_step_free_route(t.x, t.y) <= gen.STEP_FREE_REACH, t.id


def test_elders_and_wheelchair_users(event):
    elders = [g for g in event.guests if g.is_elder]
    wheelchair = [g for g in event.guests if g.uses_wheelchair]
    assert len(elders) == 20
    assert len(wheelchair) == 10
    assert sum(g.is_elder for g in wheelchair) == 4
    assert len({g.party_id for g in wheelchair}) == 10  # one wheelchair user per party


def test_uncles_must_sit_apart_and_are_in_different_parties(event):
    uncles = {g.name: g for g in event.guests if g.name.startswith("Uncle ")}
    assert set(uncles) == {"Uncle Rakesh", "Uncle Mahesh"}
    rakesh, mahesh = uncles["Uncle Rakesh"], uncles["Uncle Mahesh"]
    assert [(r.type, r.guest_ids) for r in event.rules] == [("apart", (rakesh.id, mahesh.id))]
    assert rakesh.party_id != mahesh.party_id
    assert not rakesh.is_elder and not mahesh.is_elder


def test_every_party_fits_at_one_table(event):
    assert max(sum(g.seats for g in members) for members in event.parties().values()) <= 10


def test_sample_event_is_feasible(event):
    report = check_feasibility(event)
    assert report.ok, report.errors


def test_same_seed_gives_the_same_event():
    assert gen.generate_event(7).to_dict() == gen.generate_event(7).to_dict()


def test_different_seeds_give_different_events():
    assert gen.generate_event(7).to_dict() != gen.generate_event(8).to_dict()


def test_cli_writes_a_loadable_event(tmp_path, capsys):
    out = tmp_path / "event.json"
    assert gen.main(["--seed", "3", "--out", str(out)]) == 0
    assert load_event(out).to_dict() == gen.generate_event(3).to_dict()
    assert "400 guests in 110 parties" in capsys.readouterr().out
