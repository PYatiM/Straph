"""Merge strategy interface and configurable k-tails state merging algorithm."""

from __future__ import annotations

from collections import deque
from typing import Any, Protocol, runtime_checkable

from services.model_builder.prefix_tree import PrefixTreeNode


@runtime_checkable
class MergeStrategyProtocol(Protocol):
    """Protocol for prefix-tree state merging strategies."""

    def merge_states(
        self, root: PrefixTreeNode
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Merge prefix tree nodes into canonical FSM states and transitions."""
        ...


def _parse_operation(op_template: str) -> dict[str, str]:
    """Parse an operation template string into method and path_template."""
    parts = op_template.strip().split(None, 1)
    if len(parts) == 2:
        method, path = parts[0].upper(), parts[1]
    else:
        method, path = "POST", parts[0] if parts else "/"
    if not path.startswith("/"):
        path = f"/{path}"
    return {"method": method, "path_template": path}


class KTailsMergeStrategy:
    """Biermann-Feldman k-tails state merging on a PrefixTreeAcceptor."""

    def __init__(self, k: int = 2) -> None:
        if k < 0:
            raise ValueError("k must be non-negative")
        self.k = k

    def _compute_k_futures(self, node: PrefixTreeNode, depth: int) -> frozenset[tuple[str, ...]]:
        """Extract all future strings of length <= k reachable from node."""
        if depth == 0:
            return frozenset({()})

        futures: set[tuple[str, ...]] = set()
        if node.is_terminal or not node.children:
            futures.add(())

        for op, child in sorted(node.children.items()):
            for sub in self._compute_k_futures(child, depth - 1):
                futures.add((op, *sub))

        return frozenset(futures)

    def merge_states(
        self, root: PrefixTreeNode
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Merge prefix tree nodes sharing identical k-future language sets."""
        # Collect all nodes in deterministic BFS order
        all_nodes: list[PrefixTreeNode] = []
        queue: deque[PrefixTreeNode] = deque([root])
        while queue:
            curr = queue.popleft()
            all_nodes.append(curr)
            for _, child in sorted(curr.children.items()):
                queue.append(child)

        # Compute k-future signature per node
        node_signatures: dict[str, frozenset[tuple[str, ...]]] = {
            node.node_id: self._compute_k_futures(node, self.k) for node in all_nodes
        }

        # Group nodes by signature in deterministic discovery order
        sig_to_nodes: dict[frozenset[tuple[str, ...]], list[PrefixTreeNode]] = {}
        for node in all_nodes:
            sig = node_signatures[node.node_id]
            sig_to_nodes.setdefault(sig, []).append(node)

        root_sig = node_signatures[root.node_id]
        sig_to_state_id: dict[frozenset[tuple[str, ...]], str] = {root_sig: "S0"}

        # Assign S_FINAL to a pure terminal sink (if distinct from root), and S1..Sn to others
        next_idx = 1
        final_assigned = False
        for sig, nodes in sig_to_nodes.items():
            if sig == root_sig:
                continue
            is_pure_sink = all(n.is_terminal and not n.children for n in nodes)
            if is_pure_sink and not final_assigned:
                sig_to_state_id[sig] = "S_FINAL"
                final_assigned = True
            else:
                sig_to_state_id[sig] = f"S{next_idx}"
                next_idx += 1

        # Build canonical state list
        states: list[dict[str, Any]] = []
        for sig, nodes in sig_to_nodes.items():
            state_id = sig_to_state_id[sig]
            is_terminal = any(n.is_terminal for n in nodes)
            states.append(
                {
                    "state_id": state_id,
                    "terminal": is_terminal,
                    "description": f"Merged state {state_id} ({len(nodes)} prefix node(s))",
                }
            )

        # Aggregate transitions by (operation, to_state) to preserve target-uniqueness
        edge_map: dict[tuple[str, str], dict[str, Any]] = {}
        for node in all_nodes:
            from_state = sig_to_state_id[node_signatures[node.node_id]]
            for op, child in sorted(node.children.items()):
                to_state = sig_to_state_id[node_signatures[child.node_id]]
                key = (op, to_state)
                if key not in edge_map:
                    edge_map[key] = {
                        "operation": _parse_operation(op),
                        "from_states": [],
                        "to_state": to_state,
                        "support_count": 0,
                    }
                if from_state not in edge_map[key]["from_states"]:
                    edge_map[key]["from_states"].append(from_state)
                edge_map[key]["support_count"] += child.count

        transitions: list[dict[str, Any]] = []
        for idx, ((_, _), edge) in enumerate(sorted(edge_map.items()), start=1):
            transitions.append(
                {
                    "transition_id": f"T{idx}",
                    "operation": edge["operation"],
                    "from_states": edge["from_states"],
                    "to_state": edge["to_state"],
                    "allowed_roles": ["customer"],
                    "single_use": False,
                    "provenance": "trace",
                    "support_count": edge["support_count"],
                    "review_status": "candidate",
                }
            )

        return states, transitions
