"""Unit tests for services.model_builder.prefix_tree."""

from __future__ import annotations

from services.model_builder.prefix_tree import PrefixTreeAcceptor, PrefixTreeNode


def test_prefix_tree_merges_identical_prefixes_and_aggregates_counts() -> None:
    sequences = [
        ["POST /orders", "POST /orders/{id}/payment", "POST /orders/{id}/fulfill"],
        ["POST /orders", "POST /orders/{id}/payment", "POST /orders/{id}/cancel"],
        ["POST /orders", "POST /orders/{id}/cancel"],
    ]

    root = PrefixTreeAcceptor.build_tree(sequences)
    assert isinstance(root, PrefixTreeNode)
    assert root.count == 3
    assert root.is_terminal is False
    assert list(root.children.keys()) == ["POST /orders"]

    created_node = root.children["POST /orders"]
    assert created_node.count == 3
    assert created_node.is_terminal is False
    assert list(created_node.children.keys()) == [
        "POST /orders/{id}/cancel",
        "POST /orders/{id}/payment",
    ]

    cancel_early = created_node.children["POST /orders/{id}/cancel"]
    assert cancel_early.count == 1
    assert cancel_early.is_terminal is True

    paid_node = created_node.children["POST /orders/{id}/payment"]
    assert paid_node.count == 2
    assert paid_node.is_terminal is False
    assert paid_node.children["POST /orders/{id}/fulfill"].count == 1
    assert paid_node.children["POST /orders/{id}/fulfill"].is_terminal is True
    assert paid_node.children["POST /orders/{id}/cancel"].count == 1
    assert paid_node.children["POST /orders/{id}/cancel"].is_terminal is True


def test_prefix_tree_is_deterministic_across_repeated_runs_and_orderings() -> None:
    seq_a = ["POST /orders", "POST /orders/{id}/payment", "POST /orders/{id}/fulfill"]
    seq_b = ["POST /orders", "POST /orders/{id}/cancel"]
    seq_c = ["POST /orders", "POST /orders/{id}/payment", "POST /orders/{id}/refund"]

    tree1 = PrefixTreeAcceptor.build_tree([seq_a, seq_b, seq_c])
    tree2 = PrefixTreeAcceptor.build_tree([seq_c, seq_a, seq_b])
    tree3 = PrefixTreeAcceptor.build_tree([seq_b, seq_c, seq_a])

    rendered1 = PrefixTreeAcceptor.render_text(tree1)
    rendered2 = PrefixTreeAcceptor.render_text(tree2)
    rendered3 = PrefixTreeAcceptor.render_text(tree3)

    assert rendered1 == rendered2 == rendered3
    assert "N0 (count=3)" in rendered1
    assert "[TERMINAL]" in rendered1


def test_prefix_tree_empty_sequences() -> None:
    root = PrefixTreeAcceptor.build_tree([])
    assert root.node_id == "N0"
    assert root.count == 0
    assert root.children == {}
    assert root.is_terminal is False
