"""Decision graph schema and projection (proposal §graph, docs/GRAPH_SCHEMA.md).

SQLite remains the system of record. The graph is a *projection* built from
it: the same node and edge types are used by the API response, the Cytoscape
view planned for FYP-II, and the Neo4j Community load in docs/graph/schema.cypher.
Nothing here infers new facts; it only reshapes saved records.
"""
from collections import deque

NODE_TYPES = {
    "Meeting": "A recorded or imported meeting in one project.",
    "Decision": "A decision with its current status, owner and deadline.",
    "Person": "A project member, or a named owner/assignee who is not a member.",
    "Task": "A unit of work, optionally grouped under a parent decision.",
    "Utterance": "A timestamped source statement used as evidence.",
    "Dependency": "A non-decision upstream: a person or external system a decision waits on.",
}

# (source type, edge type, target type, meaning)
EDGE_TYPES = (
    ("Decision", "TAKEN_IN", "Meeting", "The meeting where the decision was first made."),
    ("Decision", "OWNED_BY", "Person", "The person responsible for the decision."),
    ("Decision", "HAS_TASK", "Task", "The decision groups this task."),
    ("Task", "ASSIGNED_TO", "Person", "The task's assignee."),
    ("Task", "RELATED_TO_MEETING", "Meeting", "A meeting in which the task was discussed."),
    ("Decision", "DEPENDS_ON", "Decision", "The source decision needs the target decision."),
    ("Decision", "DEPENDS_ON", "Dependency", "The source decision needs a person or system."),
    ("Utterance", "EVIDENCE_FOR", "Decision", "The statement that supports a decision or update."),
    ("Utterance", "SPOKEN_IN", "Meeting", "The meeting an evidence statement comes from."),
    ("Decision", "SUPERSEDES", "Decision", "The source decision replaced the target decision."),
)
EDGE_NAMES = sorted({edge for _, edge, _, _ in EDGE_TYPES})

OPEN_STATUSES = {"Active", "At Risk", "Blocked", "Delayed"}
# An upstream decision in one of these states puts open dependants At Risk (derived).
RISK_CAUSES = {"Blocked", "Cancelled", "Superseded"}


def would_create_cycle(edges, upstream, downstream):
    """True if adding ``downstream DEPENDS_ON upstream`` closes a loop.

    ``edges`` are (upstream, downstream) pairs. A cycle exists when upstream
    can already be reached by following dependants from downstream.
    """
    if upstream == downstream:
        return True
    dependants = {}
    for source, target in edges:
        dependants.setdefault(source, set()).add(target)
    seen, queue = {downstream}, deque([downstream])
    while queue:
        node = queue.popleft()
        for nxt in dependants.get(node, ()):
            if nxt == upstream:
                return True
            if nxt not in seen:
                seen.add(nxt)
                queue.append(nxt)
    return False


def downstream_of(edges, decision_id):
    """Every decision that depends on ``decision_id``, directly or through a chain."""
    dependants = {}
    for source, target in edges:
        dependants.setdefault(source, set()).add(target)
    found, queue = [], deque([decision_id])
    while queue:
        for nxt in sorted(dependants.get(queue.popleft(), ())):
            if nxt not in found and nxt != decision_id:
                found.append(nxt)
                queue.append(nxt)
    return found


def _person_key(user_id, name):
    if user_id:
        return f"person:{user_id}"
    if name and name.strip() and name.strip().lower() != "unassigned":
        return "person:name:" + " ".join(name.lower().split())
    return None


def project_graph(meetings, decisions, tasks, dependencies, members, targets=()):
    """Build {nodes, edges, derived_risk} for one project from saved records."""
    nodes, edges = {}, []

    def node(node_id, node_type, label, **data):
        nodes.setdefault(node_id, {"id": node_id, "type": node_type, "label": label, **data})
        return node_id

    def edge(source, edge_type, target, **data):
        edges.append({"id": f"{edge_type}:{source}>{target}", "source": source,
                      "target": target, "type": edge_type, **data})

    def person(user_id, name):
        key = _person_key(user_id, name)
        if key is None:
            return None
        return node(key, "Person", name, user_id=user_id, member=bool(user_id))

    for member in members:
        node(f"person:{member['user_id']}", "Person", member["name"],
             user_id=member["user_id"], member=True, role=member["role"])
    meeting_ids = set()
    for meeting in meetings:
        meeting_ids.add(meeting["id"])
        node(f"meeting:{meeting['id']}", "Meeting", meeting["title"],
             created_at=meeting["created_at"], source_type=meeting.get("source_type"))

    decision_ids = {decision["id"] for decision in decisions}
    for decision in decisions:
        key = node(f"decision:{decision['id']}", "Decision", decision["text"],
                   status=decision["status"], owner=decision["owner"], deadline=decision["deadline"],
                   needs_reassignment=bool(decision.get("needs_reassignment")))
        if decision["meeting_id"] in meeting_ids:
            edge(key, "TAKEN_IN", f"meeting:{decision['meeting_id']}")
        owner = person(decision.get("owner_user_id"), decision.get("owner"))
        if owner:
            edge(key, "OWNED_BY", owner)
        utterance = node(
            f"utterance:{decision['meeting_id']}:{decision['evidence_segment_id']}", "Utterance",
            decision["evidence_text"], meeting_id=decision["meeting_id"],
            segment_id=decision["evidence_segment_id"], start=decision["evidence_start"],
            end=decision["evidence_end"],
        )
        edge(utterance, "EVIDENCE_FOR", key)
        if decision["meeting_id"] in meeting_ids:
            edge(utterance, "SPOKEN_IN", f"meeting:{decision['meeting_id']}")
        if decision.get("replacement_id") in decision_ids:
            edge(f"decision:{decision['replacement_id']}", "SUPERSEDES", key)

    for task in tasks:
        key = node(f"task:{task['id']}", "Task", task["title"], status=task["status"],
                   assignee=task["assignee"], due_date=task["due_date"])
        if task.get("decision_id") in decision_ids:
            edge(f"decision:{task['decision_id']}", "HAS_TASK", key)
        assignee = person(task.get("assignee_user_id"), task.get("assignee"))
        if assignee:
            edge(key, "ASSIGNED_TO", assignee)
        for meeting_id in task.get("meeting_ids") or [task["meeting_id"]]:
            if meeting_id in meeting_ids:
                edge(key, "RELATED_TO_MEETING", f"meeting:{meeting_id}")

    pairs = []
    for dependency in dependencies:
        upstream, downstream = dependency["upstream_decision_id"], dependency["downstream_decision_id"]
        if upstream in decision_ids and downstream in decision_ids:
            pairs.append((upstream, downstream))
            edge(f"decision:{downstream}", "DEPENDS_ON", f"decision:{upstream}",
                 source_type=dependency["source_type"])

    for target in targets:
        if target["decision_id"] not in decision_ids:
            continue
        key = node("dependency:" + " ".join(target["target"].lower().split()), "Dependency", target["target"],
                   source_type=target.get("source_type"))
        edge(f"decision:{target['decision_id']}", "DEPENDS_ON", key, source_type=target.get("source_type"))

    return {
        "node_types": list(NODE_TYPES),
        "edge_types": EDGE_NAMES,
        "nodes": list(nodes.values()),
        "edges": edges,
        "derived_risk": derived_risk(decisions, pairs),
    }


def derived_risk(decisions, pairs):
    """Open decisions put At Risk by a Blocked/Cancelled/Superseded upstream.

    Returned as warnings with their cause; the stored status is not changed
    (direct evidence always wins, and derived risk is never stronger than At Risk).
    """
    status = {decision["id"]: decision["status"] for decision in decisions}
    warnings = {}
    for upstream, _ in pairs:
        if status.get(upstream) not in RISK_CAUSES:
            continue
        for affected in downstream_of(pairs, upstream):
            if status.get(affected) in OPEN_STATUSES:
                warnings.setdefault(affected, []).append(
                    {"upstream_decision_id": upstream, "upstream_status": status[upstream]})
    return [{"decision_id": decision_id, "derived_status": "At Risk", "causes": causes}
            for decision_id, causes in warnings.items()]


def impact_of_person(graph, person_id):
    """Open decisions affected if a person is unavailable: owned ones plus their dependants."""
    decisions = {item["id"]: item for item in graph["nodes"] if item["type"] == "Decision"}
    owned = [edge["source"] for edge in graph["edges"]
             if edge["type"] == "OWNED_BY" and edge["target"] == person_id]
    pairs = [(edge["target"], edge["source"]) for edge in graph["edges"]
             if edge["type"] == "DEPENDS_ON" and edge["target"] in decisions]
    affected = []
    for key in owned:
        for item in [key, *downstream_of(pairs, key)]:
            if item not in affected and decisions[item]["status"] in OPEN_STATUSES:
                affected.append(item)
    return affected


def impact_of_decision(graph, decision_key):
    """Open decisions affected if ``decision_key`` is blocked: its dependants through any chain."""
    decisions = {item["id"]: item for item in graph["nodes"] if item["type"] == "Decision"}
    if decision_key not in decisions:
        return []
    pairs = [(edge["target"], edge["source"]) for edge in graph["edges"]
             if edge["type"] == "DEPENDS_ON" and edge["target"] in decisions]
    return [item for item in downstream_of(pairs, decision_key) if decisions[item]["status"] in OPEN_STATUSES]


def cypher_statements(graph):
    """MERGE statements that load one projected graph into Neo4j Community."""
    def literal(value):
        if value is None:
            return "null"
        if isinstance(value, bool):
            return "true" if value else "false"
        if isinstance(value, (int, float)):
            return repr(value)
        return "'" + str(value).replace("\\", "\\\\").replace("'", "\\'") + "'"

    statements = []
    for item in graph["nodes"]:
        props = ", ".join(f"n.{key} = {literal(value)}" for key, value in item.items()
                          if key not in ("id", "type") and not isinstance(value, (list, dict)))
        statements.append(f"MERGE (n:{item['type']} {{id: {literal(item['id'])}}})"
                          + (f" SET {props}" if props else "") + ";")
    for item in graph["edges"]:
        statements.append(
            f"MATCH (a {{id: {literal(item['source'])}}}), (b {{id: {literal(item['target'])}}}) "
            f"MERGE (a)-[:{item['type']}]->(b);")
    return statements
