"""Atomic model version swap and activation in Neo4j."""

from __future__ import annotations

from typing import Any

from services.model_builder.neo4j_loader import InMemoryGraphDriver, InMemoryGraphSession

ARCHIVE_ACTIVE_NODES_QUERY = """
MATCH (n:Active)
WHERE n:State OR n:Transition
SET n:ArchivedVersion,
    n.version = coalesce(n.version, $old_version)
REMOVE n:Active, n:CurrentVersion
"""

LOAD_ACTIVE_STATES_QUERY = """
UNWIND $states AS state
CREATE (s:State:Active:CurrentVersion {
    id: state.id,
    state_id: state.id,
    terminal: state.terminal,
    description: state.description,
    version: $new_version
})
"""

LOAD_ACTIVE_TRANSITIONS_QUERY = """
UNWIND $transitions AS t
CREATE (tr:Transition:Active:CurrentVersion {
    id: t.id,
    transition_id: t.id,
    operation: t.operation,
    single_use: t.single_use,
    provenance: t.provenance,
    support_count: t.support_count,
    allowed_roles: t.allowed_roles,
    review_status: t.review_status,
    method: t.method,
    path_template: t.path_template,
    version: $new_version
})
"""

UPDATE_METADATA_QUERY = """
MERGE (m:ModelMetadata {id: 'active'})
SET m.active_version = $new_version
"""


class AtomicNeo4jUpdater:
    """Performs transactional model version swaps and activation in Neo4j."""

    @staticmethod
    def _prepare_payload(
        model_dict: dict[str, Any],
    ) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]]]:
        new_version = str(model_dict.get("model_version", "unknown"))
        states = [
            {
                "id": st["state_id"],
                "terminal": bool(st.get("terminal", False)),
                "description": str(st.get("description", "")),
            }
            for st in model_dict.get("states", [])
        ]
        transitions = []
        for tr in model_dict.get("transitions", []):
            op = tr.get("operation", {})
            method = str(op.get("method", "")).upper()
            path = str(op.get("path_template", ""))
            transitions.append(
                {
                    "id": tr["transition_id"],
                    "operation": f"{method} {path}".strip(),
                    "method": method,
                    "path_template": path,
                    "single_use": bool(tr.get("single_use", False)),
                    "provenance": str(tr.get("provenance", "spec")),
                    "support_count": int(tr.get("support_count", 0)),
                    "allowed_roles": list(tr.get("allowed_roles", [])),
                    "review_status": str(tr.get("review_status", "confirmed")),
                }
            )
        return new_version, states, transitions

    def _activate_in_memory(
        self,
        driver: InMemoryGraphDriver,
        new_model_dict: dict[str, Any],
    ) -> None:
        new_version, states, transitions = self._prepare_payload(new_model_dict)
        metadata_bucket = driver.nodes.setdefault("ModelMetadata", {})
        old_version = metadata_bucket.get("active", {}).get("active_version", "archived")

        # 1. Archive existing active State and Transition nodes
        for label_group in ("State", "Transition"):
            bucket = driver.nodes.get(label_group, {})
            archived_entries: dict[str, dict[str, Any]] = {}
            for node_id, props in list(bucket.items()):
                node_labels = set(props.get("_labels", {label_group, "Active"}))
                if "Active" in node_labels:
                    node_labels.discard("Active")
                    node_labels.discard("CurrentVersion")
                    node_labels.add("ArchivedVersion")
                    props["_labels"] = node_labels
                    props["version"] = props.get("version", old_version)
                archived_key = (
                    f"{node_id}@{props['version']}" if "Active" not in node_labels else node_id
                )
                archived_entries[archived_key] = props
            driver.nodes[label_group] = archived_entries

        # 2. Load new model nodes with :Active and :CurrentVersion
        for st in states:
            driver.nodes["State"][st["id"]] = {
                **st,
                "state_id": st["id"],
                "version": new_version,
                "_labels": {"State", "Active", "CurrentVersion"},
            }

        for tr in transitions:
            driver.nodes["Transition"][tr["id"]] = {
                **tr,
                "transition_id": tr["id"],
                "version": new_version,
                "_labels": {"Transition", "Active", "CurrentVersion"},
            }

        # 3. Update ModelMetadata node
        metadata_bucket["active"] = {
            "id": "active",
            "active_version": new_version,
            "_labels": {"ModelMetadata"},
        }

    def activate_model_version(self, session: Any, new_model_dict: dict[str, Any]) -> None:
        """Atomically archive old active nodes, load new active nodes, and update metadata."""
        if isinstance(session, InMemoryGraphSession):
            self._activate_in_memory(session.driver, new_model_dict)
            return
        if isinstance(session, InMemoryGraphDriver):
            self._activate_in_memory(session, new_model_dict)
            return

        new_version, states, transitions = self._prepare_payload(new_model_dict)

        def _tx_work(tx: Any) -> None:
            tx.run(ARCHIVE_ACTIVE_NODES_QUERY, {"old_version": "archived"})
            tx.run(LOAD_ACTIVE_STATES_QUERY, {"states": states, "new_version": new_version})
            tx.run(
                LOAD_ACTIVE_TRANSITIONS_QUERY,
                {"transitions": transitions, "new_version": new_version},
            )
            tx.run(UPDATE_METADATA_QUERY, {"new_version": new_version})

        if hasattr(session, "execute_write"):
            session.execute_write(_tx_work)
        elif hasattr(session, "begin_transaction"):
            with session.begin_transaction() as tx:
                _tx_work(tx)
                if hasattr(tx, "commit"):
                    tx.commit()
        else:
            _tx_work(session)

    @staticmethod
    def get_active_nodes(driver_or_session: Any) -> dict[str, list[dict[str, Any]]]:
        """Query currently :Active State and Transition nodes."""
        driver = (
            driver_or_session.driver
            if isinstance(driver_or_session, InMemoryGraphSession)
            else driver_or_session
        )
        if isinstance(driver, InMemoryGraphDriver):
            active_states = [
                props
                for props in driver.get_states().values()
                if "Active" in props.get("_labels", set())
            ]
            active_transitions = [
                props
                for props in driver.get_transitions().values()
                if "Active" in props.get("_labels", set())
            ]
            return {"states": active_states, "transitions": active_transitions}

        session = driver.session() if hasattr(driver, "session") else driver
        st_res = session.run("MATCH (s:State:Active) RETURN s")
        tr_res = session.run("MATCH (t:Transition:Active) RETURN t")
        return {
            "states": [dict(r["s"]) for r in st_res],
            "transitions": [dict(r["t"]) for r in tr_res],
        }
