"""Unit tests for services.model_builder.merge_strategy."""

from __future__ import annotations

from services.model_builder.merge_strategy import KTailsMergeStrategy, MergeStrategyProtocol
from services.model_builder.prefix_tree import PrefixTreeAcceptor


def test_k_tails_implements_protocol() -> None:
    strategy = KTailsMergeStrategy(k=2)
    assert isinstance(strategy, MergeStrategyProtocol)


def test_k_tails_varying_k_changes_state_compression() -> None:
    # Two branches share a 1-step future ("POST /orders/{id}/step2") from different prefixes,
    # but diverge at step 3 ("POST /orders/{id}/fulfill" vs "POST /orders/{id}/refund").
    sequences = [
        [
            "POST /orders",
            "POST /orders/{id}/branchA",
            "POST /orders/{id}/step2",
            "POST /orders/{id}/fulfill",
        ],
        [
            "POST /orders",
            "POST /orders/{id}/branchB",
            "POST /orders/{id}/step2",
            "POST /orders/{id}/refund",
        ],
    ]
    root = PrefixTreeAcceptor.build_tree(sequences)

    states_k1, transitions_k1 = KTailsMergeStrategy(k=1).merge_states(root)
    states_k2, transitions_k2 = KTailsMergeStrategy(k=2).merge_states(root)

    # With k=1, the nodes after branchA and branchB both have 1-future {("POST /orders/{id}/step2",)}
    # so they merge into fewer states than k=2, where their 2-futures differ.
    assert len(states_k1) < len(states_k2)
    assert any(s["state_id"] == "S0" for s in states_k1)
    assert any(s["state_id"] == "S_FINAL" for s in states_k1)
    assert len(transitions_k1) > 0
    assert len(transitions_k2) > 0


def test_k_tails_checkout_sequences_deterministic() -> None:
    sequences = [
        ["POST /orders", "POST /orders/{id}/payment", "POST /orders/{id}/fulfill"],
        ["POST /orders", "POST /orders/{id}/payment", "POST /orders/{id}/cancel"],
        ["POST /orders", "POST /orders/{id}/cancel"],
    ]
    root = PrefixTreeAcceptor.build_tree(sequences)
    s1, t1 = KTailsMergeStrategy(k=2).merge_states(root)
    s2, t2 = KTailsMergeStrategy(k=2).merge_states(root)

    assert s1 == s2
    assert t1 == t2
    assert s1[0]["state_id"] == "S0"
