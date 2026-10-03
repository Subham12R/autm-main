import json

import pytest
from pydantic import ValidationError

from autm.protocol import (
    FROM_PYTHON,
    FROM_SWIFT,
    TYPE_TO_MODEL,
    AppRef,
    AXNode,
    BlobState,
    Envelope,
    Tree,
    UiState,
    make,
    parse,
)


def test_every_type_has_a_direction():
    assert set(TYPE_TO_MODEL) == FROM_PYTHON | FROM_SWIFT


def test_round_trip_with_optional_and_nested_fields():
    tree = Tree(app="com.apple.Safari", nodes=[
        AXNode(id="1", role="AXWindow", frame=[0, 0, 800, 600], enabled=True, focused=True, children=[
            AXNode(id="2", role="AXButton", title="Save", frame=[10, 10, 60, 20], enabled=True,
                   focused=False, children=[]),
        ]),
    ])
    env = make("tree", tree, reply_to="abc")
    env2, payload = parse(env.model_dump_json(exclude_none=True))
    assert env2.type == "tree" and env2.reply_to == "abc"
    assert payload == tree
    assert "value" not in json.loads(env.model_dump_json(exclude_none=True))["payload"]["nodes"][0]


def test_enum_values_on_the_wire():
    env = make("ui_state", UiState(agent_id="main", state=BlobState.ALERT, expand=True))
    assert json.loads(env.model_dump_json())["payload"]["state"] == "alert"


def test_unknown_type_parses_without_payload():
    env, payload = parse(Envelope(type="mystery", payload={"x": 1}).model_dump_json())
    assert env.type == "mystery" and payload is None


@pytest.mark.parametrize("raw", [
    "{not json",
    '{"v": 1}',
    Envelope(type="ui_state", payload={"agent_id": "main", "state": "dancing"}).model_dump_json(),
    Envelope(type="task_finished", payload={}).model_dump_json(),
])
def test_bad_frames_raise_validation_error(raw):
    with pytest.raises(ValidationError):
        parse(raw)


def test_make_rejects_mismatched_payload():
    with pytest.raises(TypeError):
        make("task_started", AppRef(bundle_id="x"))
