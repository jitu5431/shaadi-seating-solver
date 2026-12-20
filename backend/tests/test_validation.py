from shaadi.models import Event, Guest, Rule, Table
from shaadi.validation import check_feasibility, largest_apart_group, validate_event


def guest(n: int, party: str = "P1", age: int = 30, wheelchair: bool = False) -> Guest:
    return Guest(f"G{n}", f"Guest {n}", party, age, uses_wheelchair=wheelchair)


def table(n: int, capacity: int = 10, zone: str = "normal", accessible: bool = False) -> Table:
    return Table(f"T{n}", capacity, zone, accessible)


def apart(a: int, b: int) -> Rule:
    return Rule(guest_ids=[f"G{a}", f"G{b}"])


def test_small_valid_event_passes():
    event = Event(guests=[guest(1), guest(2, "P2")], tables=[table(1), table(2)], rules=[apart(1, 2)])
    assert validate_event(event).ok
    report = check_feasibility(event)
    assert report.ok
    assert report.errors == [] and report.warnings == []
    assert "Seats: 2 seat-equivalents needed for 2 guests; the tables hold 20 seats (2 tables), 18 spare." in report.info
    assert "Apart rules: 1 pair must sit at different tables." in report.info


def test_empty_event_is_an_error():
    report = validate_event(Event())
    assert "The event has no guests." in report.errors
    assert "The event has no tables." in report.errors


def test_repeated_ids_are_errors():
    event = Event(guests=[guest(1), guest(1)], tables=[table(1), table(1)])
    report = validate_event(event)
    assert any("Guest ids must be unique" in m and "G1" in m for m in report.errors)
    assert any("Table ids must be unique" in m and "T1" in m for m in report.errors)


def test_rule_with_unknown_guest_is_an_error():
    event = Event(guests=[guest(1)], tables=[table(1)], rules=[apart(1, 99)])
    assert validate_event(event).errors == ["Rule 1 (apart) names unknown guest(s): G99."]


def test_rule_with_same_guest_twice_is_an_error():
    event = Event(guests=[guest(1)], tables=[table(1)], rules=[apart(1, 1)])
    assert validate_event(event).errors == ["Rule 1 asks Guest 1 (G1) to sit apart from themselves."]


def test_repeated_rule_is_only_a_warning():
    event = Event(guests=[guest(1), guest(2, "P2")], tables=[table(1), table(2)], rules=[apart(1, 2), apart(2, 1)])
    report = validate_event(event)
    assert report.ok
    assert report.warnings and "Rule 2 repeats rule 1" in report.warnings[0]


def test_not_enough_seats_is_infeasible():
    event = Event(guests=[guest(n) for n in range(12)], tables=[table(1)])
    report = check_feasibility(event)
    assert not report.ok
    assert report.errors[0] == (
        "Not enough seats: 12 seat-equivalents are needed for 12 guests, "
        "but the tables hold only 10 seats (1 table). Add at least 2 seats."
    )


def test_wheelchair_users_count_double_towards_seats():
    guests = [guest(n) for n in range(7)] + [guest(7, wheelchair=True), guest(8, wheelchair=True)]
    report = check_feasibility(Event(guests=guests, tables=[table(1, accessible=True)]))
    assert not report.ok
    assert "11 seat-equivalents are needed for 9 guests, 2 wheelchair users counting as 2" in report.errors[0]


def test_not_enough_accessible_space_is_infeasible():
    guests = [guest(n, party=f"P{n}", wheelchair=True) for n in range(3)]
    tables = [table(1, capacity=4, accessible=True), table(2), table(3)]
    report = check_feasibility(Event(guests=guests, tables=tables))
    assert not report.ok
    assert report.errors == [
        "Not enough accessible space: wheelchair users need 6 seat-equivalents (3 users x 2), "
        "but the accessible tables hold only 4 seats (1 table)."
    ]


def test_wheelchair_users_without_accessible_tables_is_infeasible():
    report = check_feasibility(Event(guests=[guest(1, wheelchair=True)], tables=[table(1)]))
    assert report.errors == ["No table is marked accessible, so 1 wheelchair user cannot be seated."]


def test_party_larger_than_any_table_is_a_warning_not_an_error():
    event = Event(guests=[guest(n, party="P7") for n in range(12)], tables=[table(1), table(2)])
    report = check_feasibility(event)
    assert report.ok
    assert report.warnings == [
        "Party P7 needs 12 seat-equivalents but the largest table seats 10; it will be split across at least 2 tables."
    ]


def test_apart_rules_needing_more_tables_than_exist_are_infeasible():
    guests = [guest(1, "P1"), guest(2, "P2"), guest(3, "P3")]
    event = Event(guests=guests, tables=[table(1), table(2)], rules=[apart(1, 2), apart(2, 3), apart(1, 3)])
    report = check_feasibility(event)
    assert not report.ok
    assert report.errors[0].startswith("Apart rules contradict each other: 3 guests must all sit at different tables")
    assert report.errors[0].endswith("but the room has only 2 tables.")


def test_wheelchair_users_who_must_sit_apart_need_separate_accessible_tables():
    guests = [guest(1, "P1", wheelchair=True), guest(2, "P2", wheelchair=True)]
    event = Event(guests=guests, tables=[table(1, accessible=True), table(2)], rules=[apart(1, 2)])
    report = check_feasibility(event)
    assert any(
        "contradict the accessible tables: 2 wheelchair users" in m and m.endswith("only 1 accessible table.")
        for m in report.errors
    )


def test_apart_pair_inside_one_party_is_a_warning():
    event = Event(guests=[guest(1, "P1"), guest(2, "P1")], tables=[table(1), table(2)], rules=[apart(1, 2)])
    report = check_feasibility(event)
    assert report.ok
    assert report.warnings == [
        "Guest 1 (G1) and Guest 2 (G2) must sit apart but are both in party P1; that party will be split."
    ]


def test_elders_families_overflowing_warm_tables_is_a_warning():
    guests = [guest(1, "P1", age=80)] + [guest(n, "P1") for n in range(2, 6)]
    event = Event(guests=guests, tables=[table(1, capacity=4, zone="warm"), table(2)])
    report = check_feasibility(event)
    assert report.ok
    assert any("Elders' families need 5 seats to sit together at warm tables, which hold 4 seats" in m for m in report.warnings)


def test_data_errors_skip_the_feasibility_checks():
    event = Event(guests=[guest(1), guest(1)], tables=[table(1)])
    report = check_feasibility(event)
    assert not report.ok
    assert report.info == ["Feasibility was not checked because the event data has errors."]


def test_largest_apart_group_finds_the_biggest_clique():
    pairs = [("A", "B"), ("B", "C"), ("A", "C"), ("C", "D"), ("D", "E")]
    assert largest_apart_group(pairs) == ["A", "B", "C"]
    assert largest_apart_group([]) == []


def test_elders_need_enough_draught_free_seats():
    guests = [guest(n, f"P{n}", age=75) for n in range(1, 4)]
    tables = [table(1, capacity=10, zone="draughty"), table(2, capacity=2)]
    report = check_feasibility(Event(guests=guests, tables=tables))
    assert report.errors == [
        "Not enough draught-free seats: elders need 3 seat-equivalents (3 elders) away from the draught, "
        "but the warm and normal tables hold only 2 seats. "
        "Change some draughty tables to normal, or add tables away from the entrance."
    ]


def test_elders_who_use_wheelchairs_need_accessible_tables_away_from_the_draught():
    guests = [guest(1, age=88, wheelchair=True)]
    tables = [table(1, zone="draughty", accessible=True), table(2)]
    report = check_feasibility(Event(guests=guests, tables=tables))
    assert report.errors == [
        "Not enough accessible seats away from the draught: elders who use wheelchairs need 2 seat-equivalents "
        "(1 elder), but accessible warm and normal tables hold only 0 seats. "
        "Mark another warm or normal table as accessible."
    ]


def test_elders_who_must_sit_apart_need_separate_draught_free_tables():
    guests = [guest(1, "P1", age=80), guest(2, "P2", age=81)]
    tables = [table(1), table(2, zone="draughty")]
    report = check_feasibility(Event(guests=guests, tables=tables, rules=[apart(1, 2)]))
    assert report.errors == [
        "Apart rules contradict the draught rule: 2 elders must all sit at different tables "
        "(Guest 1 (G1), Guest 2 (G2)), but the room has only 1 table away from the draught."
    ]


def test_elders_with_enough_draught_free_seats_pass_and_get_an_info_line():
    guests = [guest(1, "P1", age=90), guest(2, "P1")]
    report = check_feasibility(Event(guests=guests, tables=[table(1, zone="warm"), table(2, zone="draughty")]))
    assert report.ok
    assert (
        "Draught rule: elders need 1 seat-equivalent away from the draught; the warm and normal tables hold 10 seats."
        in report.info
    )


def test_no_warm_tables_is_a_warning():
    report = check_feasibility(Event(guests=[guest(1, age=72)], tables=[table(1)]))
    assert report.ok
    assert report.warnings == ["No table is warm, so 1 elder will sit at normal tables."]


def test_each_wheelchair_user_needs_two_seats_at_one_accessible_table():
    """Three accessible tables of 3 seats hold 9 seats, but only one wheelchair each: the seat
    total alone said 4 wheelchair users (8 seat-equivalents) fit, and the solver then failed."""
    guests = [guest(n, party=f"P{n}", wheelchair=True) for n in range(4)]
    tables = [table(n, capacity=3, accessible=True) for n in range(1, 4)] + [table(4)]
    report = check_feasibility(Event(guests=guests, tables=tables))
    assert report.errors == [
        "Not enough room at accessible tables: a wheelchair user takes 2 seat-equivalents at one table, so the "
        "accessible tables (3 tables, the largest with 3 seats) can seat only 3 wheelchair users, but 4 wheelchair "
        "users need a place. Make the accessible tables larger, or mark another table as accessible."
    ]
    assert check_feasibility(Event(guests=guests[:3], tables=tables)).ok


def test_one_seat_accessible_tables_cannot_take_a_wheelchair():
    tables = [table(1, capacity=1, accessible=True), table(2, capacity=1, accessible=True), table(3)]
    report = check_feasibility(Event(guests=[guest(1, wheelchair=True)], tables=tables))
    assert report.errors == [
        "Not enough room at accessible tables: a wheelchair user takes 2 seat-equivalents at one table, so the "
        "accessible tables (2 tables, the largest with 1 seat) can seat only 0 wheelchair users, but 1 wheelchair "
        "user needs a place. Make the accessible tables larger, or mark another table as accessible."
    ]


def test_elders_who_use_wheelchairs_need_two_seats_at_one_accessible_table_away_from_the_draught():
    """Accessible warm and normal tables of 3 and 1 seats hold the 4 seat-equivalents two such
    elders need, but only the table of 3 can take a wheelchair. The draughty accessible table
    has room, but not for elders."""
    guests = [guest(n, party=f"P{n}", age=80, wheelchair=True) for n in range(2)]
    tables = [
        table(1, capacity=3, accessible=True),
        table(2, capacity=1, accessible=True),
        table(3, zone="draughty", accessible=True),
        table(4),
    ]
    report = check_feasibility(Event(guests=guests, tables=tables))
    assert report.errors == [
        "Not enough room at accessible tables away from the draught: a wheelchair user takes 2 seat-equivalents "
        "at one table, so the accessible warm and normal tables can seat only 1 of the 2 elders who use "
        "wheelchairs. Make them larger, or mark another warm or normal table as accessible."
    ]
