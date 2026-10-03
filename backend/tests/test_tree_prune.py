from autm.perception.tree_prune import find, flatten, prune, render
from autm.protocol import AXNode


def node(id, role, title=None, value=None, frame=(10, 10, 100, 20), children=(), focused=False, enabled=True):
    return AXNode(id=id, role=role, title=title, value=value, frame=list(frame), enabled=enabled,
                  focused=focused, children=list(children))


def window():
    return node("n0", "AXWindow", "Untitled", frame=(0, 0, 800, 600), children=[
        node("n1", "AXGroup", children=[                       # untitled container: flattened away
            node("n2", "AXScrollArea", children=[
                node("n3", "AXTextArea", value="Hello", focused=True),
            ]),
            node("n4", "AXButton", "Save"),
            node("n5", "AXButton", "Hidden", frame=(0, 0, 0, 0)),  # zero size: dropped
            node("n6", "AXStaticText"),                            # unlabelled text: dropped
            node("n7", "AXStaticText", "Word count: 1"),
        ]),
    ])


def test_flatten_keeps_meaningful_nodes_and_drops_layout():
    ids = [it.node.id for it in flatten([window()])]
    assert ids == ["n0", "n3", "n4", "n7"]


def test_cap_keeps_focused_and_interactive_first_in_reading_order():
    kept = [it.node.id for it in prune([window()], max_nodes=2)]
    assert kept == ["n3", "n4"]       # focused text area + button beat the window and the label


def test_render_is_compact_and_flags_focus():
    text = render(prune([window()]))
    assert '[n4] Button "Save" @(10,10 100x20)' in text
    assert "*focused*" in text and "= 'Hello'" in text


def test_secure_fields_render_without_a_value():
    secure = node("n9", "AXTextField", "Password", value=None)
    assert "=" not in render(prune([secure]))


def test_find_by_role_and_title():
    items = prune([window()])
    assert find(items, role="AXButton", title="save").node.id == "n4"
    assert find(items, role="AXCheckBox") is None
