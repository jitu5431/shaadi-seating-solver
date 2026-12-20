import pytest

from shaadi.models import ELDER_AGE, WHEELCHAIR_SEATS, Event, Guest, Rule, Table, load_event, save_event


def test_elder_is_derived_from_age():
    assert ELDER_AGE == 70
    assert Guest("G1", "Asha Rao", "P1", 69).is_elder is False
    assert Guest("G2", "Shanti Rao", "P1", 70).is_elder is True


def test_is_elder_in_input_data_is_ignored():
    g = Guest.from_dict({"id": "G1", "name": "Asha Rao", "party_id": "P1", "age": 40, "is_elder": True})
    assert g.is_elder is False


def test_wheelchair_user_takes_two_seat_equivalents():
    assert WHEELCHAIR_SEATS == 2
    assert Guest("G1", "A", "P1", 30, uses_wheelchair=True).seats == 2
    assert Guest("G2", "B", "P1", 30).seats == 1


@pytest.mark.parametrize("age", [-1, 121, 30.5, "40", True])
def test_bad_age_is_rejected(age):
    with pytest.raises(ValueError, match="age"):
        Guest("G1", "A", "P1", age)


def test_guest_needs_a_party():
    with pytest.raises(ValueError, match="party_id"):
        Guest("G1", "A", "", 30)


def test_table_zone_must_be_known():
    with pytest.raises(ValueError, match="zone"):
        Table("T1", 10, zone="chilly")


@pytest.mark.parametrize("capacity", [0, -4, 7.5])
def test_table_capacity_must_be_positive_whole_number(capacity):
    with pytest.raises(ValueError, match="capacity"):
        Table("T1", capacity)


def test_rule_defaults_to_apart_and_stores_a_pair():
    rule = Rule(guest_ids=["G1", "G2"])
    assert rule.type == "apart"
    assert rule.guest_ids == ("G1", "G2")


@pytest.mark.parametrize("ids", [["G1"], ["G1", "G2", "G3"], "G1G2"])
def test_rule_needs_exactly_two_guests(ids):
    with pytest.raises(ValueError, match="two guest ids"):
        Rule(guest_ids=ids)


def test_unknown_rule_type_is_rejected():
    with pytest.raises(ValueError, match="Unknown rule type"):
        Rule(type="together", guest_ids=["G1", "G2"])


def _event() -> Event:
    return Event(
        guests=[
            Guest("G1", "Uncle Rakesh", "P1", 58),
            Guest("G2", "Shanti Verma", "P2", 82, uses_wheelchair=True),
            Guest("G3", "Isha Verma", "P2", 31),
        ],
        tables=[Table("T1", 10, "warm", True, 10.0, 12.0), Table("T2", 8, "draughty", False, 40.0, 62.0)],
        rules=[Rule(guest_ids=["G1", "G2"])],
    )


def test_parties_group_guests_in_order():
    parties = _event().parties()
    assert list(parties) == ["P1", "P2"]
    assert [g.id for g in parties["P2"]] == ["G2", "G3"]


def test_seat_totals_count_wheelchairs_double():
    event = _event()
    assert event.seats_needed == 4
    assert event.total_seats == 18


def test_event_round_trips_through_json(tmp_path):
    event = _event()
    path = tmp_path / "event.json"
    save_event(event, path)
    assert load_event(path) == event
    assert Event.from_dict(event.to_dict()) == event


def test_missing_field_names_its_location():
    with pytest.raises(ValueError, match=r"guests\[0\] is missing 'age'"):
        Event.from_dict({"guests": [{"id": "G1", "name": "A", "party_id": "P1"}]})


def test_event_data_must_be_an_object():
    with pytest.raises(ValueError, match="JSON object"):
        Event.from_dict([1, 2, 3])
