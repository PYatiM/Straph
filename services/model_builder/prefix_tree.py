"""Deterministic prefix tree acceptor (PTA) for workflow operation sequences."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class PrefixTreeNode:
    """Node in a deterministic prefix tree acceptor."""

    node_id: str
    count: int = 0
    children: dict[str, PrefixTreeNode] = field(default_factory=dict)
    is_terminal: bool = False


class PrefixTreeAcceptor:
    """Builds a deterministic prefix tree acceptor from per-object operation sequences."""

    @staticmethod
    def build_tree(sequences: list[list[str]]) -> PrefixTreeNode:
        """Ingest per-object operation sequences and build a deterministic PTA.

        Identical prefixes are merged into shared nodes with aggregated counts.
        Child dictionaries are sorted alphabetically by operation template, and
        node IDs are assigned in deterministic pre-order traversal.
        """
        root = PrefixTreeNode(node_id="N0", count=0)

        for seq in sequences:
            current = root
            current.count += 1
            for op in seq:
                if op not in current.children:
                    current.children[op] = PrefixTreeNode(node_id="", count=0)
                current = current.children[op]
                current.count += 1
            current.is_terminal = True

        # Sort children alphabetically and assign deterministic node IDs
        counter = 0

        def _finalize(node: PrefixTreeNode) -> None:
            nonlocal counter
            node.node_id = f"N{counter}"
            counter += 1
            if node.children:
                node.children = dict(sorted(node.children.items(), key=lambda item: item[0]))
                for child in node.children.values():
                    _finalize(child)

        _finalize(root)
        return root

    @staticmethod
    def render_text(node: PrefixTreeNode, _prefix: str = "", _edge: str = "ROOT") -> str:
        """Render the prefix tree as a human-readable indented string for debugging."""
        terminal_tag = " [TERMINAL]" if node.is_terminal else ""
        lines = [f"{_prefix}{_edge} -> {node.node_id} (count={node.count}){terminal_tag}"]
        child_prefix = f"{_prefix}  "
        for op, child in sorted(node.children.items(), key=lambda item: item[0]):
            lines.append(PrefixTreeAcceptor.render_text(child, child_prefix, op))
        return "\n".join(lines)
