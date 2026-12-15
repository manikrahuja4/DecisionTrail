// DecisionTrail graph schema for Neo4j Community 5.x
// Run once per database before loading a projection produced by
// backend/app/graph.py (cypher_statements). SQLite stays the system of record;
// this graph is rebuilt from it and never edited directly.

// ----- Node identity --------------------------------------------------------
// Every node id is namespaced ("decision:<uuid>", "person:<user uuid>",
// "person:name:<lowercase name>", "utterance:<meeting uuid>:<segment id>").
CREATE CONSTRAINT meeting_id   IF NOT EXISTS FOR (n:Meeting)    REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT decision_id  IF NOT EXISTS FOR (n:Decision)   REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT person_id    IF NOT EXISTS FOR (n:Person)     REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT task_id      IF NOT EXISTS FOR (n:Task)       REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT utterance_id IF NOT EXISTS FOR (n:Utterance)  REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT dependency_id IF NOT EXISTS FOR (n:Dependency) REQUIRE n.id IS UNIQUE;

// ----- Lookup indexes for dashboard and impact queries ----------------------
CREATE INDEX decision_status IF NOT EXISTS FOR (n:Decision) ON (n.status);
CREATE INDEX decision_deadline IF NOT EXISTS FOR (n:Decision) ON (n.deadline);
CREATE INDEX task_status IF NOT EXISTS FOR (n:Task) ON (n.status);

// ----- Relationship types ----------------------------------------------------
// (:Decision)-[:TAKEN_IN]->(:Meeting)
// (:Decision)-[:OWNED_BY]->(:Person)
// (:Decision)-[:HAS_TASK]->(:Task)
// (:Task)-[:ASSIGNED_TO]->(:Person)
// (:Task)-[:RELATED_TO_MEETING]->(:Meeting)
// (:Decision)-[:DEPENDS_ON]->(:Decision|Dependency)   downstream -> upstream
// (:Utterance)-[:EVIDENCE_FOR]->(:Decision)
// (:Utterance)-[:SPOKEN_IN]->(:Meeting)
// (:Decision)-[:SUPERSEDES]->(:Decision)               replacement -> replaced

// ----- Reference queries ----------------------------------------------------

// Open decisions affected if a person is unavailable (owned, then dependants).
// :param personId => 'person:<uuid>'
// MATCH (p:Person {id: $personId})<-[:OWNED_BY]-(d:Decision)
// MATCH (x:Decision)-[:DEPENDS_ON*0..]->(d)
// WHERE x.status IN ['Active', 'At Risk', 'Blocked', 'Delayed']
// RETURN DISTINCT x.id, x.label, x.status;

// Derived At Risk warnings: open decisions downstream of a Blocked,
// Cancelled or Superseded decision. Derived risk is reported, not stored.
// MATCH (x:Decision)-[:DEPENDS_ON*1..]->(u:Decision)
// WHERE u.status IN ['Blocked', 'Cancelled', 'Superseded']
//   AND x.status IN ['Active', 'At Risk', 'Blocked', 'Delayed']
// RETURN x.id, collect(DISTINCT u.id) AS causes;

// Cycle check before adding (down)-[:DEPENDS_ON]->(up); reject when a row returns.
// MATCH path = (:Decision {id: $up})-[:DEPENDS_ON*1..]->(:Decision {id: $down}) RETURN path LIMIT 1;

// Evidence trail for one decision.
// MATCH (u:Utterance)-[:EVIDENCE_FOR]->(d:Decision {id: $decisionId})
// OPTIONAL MATCH (u)-[:SPOKEN_IN]->(m:Meeting)
// RETURN m.label, u.start, u.end, u.label ORDER BY u.start;
