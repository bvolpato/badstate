import pytest

from badstate.engines.tlc import build_trace, config_text
from badstate.tlavalue import parse, parse_state


def test_values():
    assert parse("-3") == -3
    assert parse('"a \\"b\\""') == 'a "b"'
    assert parse("{1, 2}") == [1, 2]
    assert parse("<<>>") == []
    assert parse("<<1, <<TRUE>>>>") == [1, [True]]
    assert parse("[val |-> 0, rel |-> [P |-> 1, C |-> 0]]") == {"val": 0, "rel": {"P": 1, "C": 0}}
    assert parse("(0 :> [w |-> 1] @@ 1 :> [w |-> 2])") == {"0": {"w": 1}, "1": {"w": 2}}
    assert parse("1..3") == [1, 2, 3]
    with pytest.raises(ValueError):
        parse("1 2")


def test_state_with_values_on_several_lines():
    text = "/\\ a = [x |-> 1,\n  y |-> 2]\n/\\ b = {}"
    assert parse_state(text) == {"a": {"x": 1, "y": 2}, "b": []}
    assert parse_state("only = 4") == {"only": 4}


def test_a_value_that_is_not_expanded_stays_text():
    state = parse_state("/\\ a = <<{1} \\X {2}>>\n/\\ b = 1")
    assert state == {"a": "<<{1} \\X {2}>>", "b": 1}


def test_trace_names_steps_from_act():
    messages = [
        ("2217", '1: <Initial predicate>\n/\\ n = 0\n/\\ act = [name |-> "Init", actor |-> ""]'),
        (
            "2217",
            "2: <Next line 3, col 1 to line 4, col 9 of module M>\n/\\ n = 1\n"
            '/\\ act = [name |-> "Add", actor |-> "P", from |-> 1]',
        ),
    ]
    trace = build_trace(messages, {"Add": "{act.actor} adds and gets {n}."})
    assert [step.action for step in trace.steps] == ["Init", "Add"]
    assert trace.steps[1].text == "P adds and gets 1."
    assert trace.steps[1].changed == ["n"]
    assert trace.steps[1].source == 1


def test_config_text():
    text = config_text({"constants": {"N": 2, "F": ["a"], "B": False}, "invariants": ["Inv"]})
    assert 'CONSTANT F = {"a"}' in text
    assert "CONSTANT B = FALSE" in text
    assert "CHECK_DEADLOCK FALSE" in text
