import { useEffect, useMemo, useRef, useState, type FormEvent } from 'react';
import cytoscape, { type Core } from 'cytoscape';
import { History, LoaderCircle, Maximize2, Network, Plus, Trash2, X } from 'lucide-react';
import { api, jsonBody } from './api';
import { useWorkspace } from './workspace';
import { DecisionHistory } from './history';
import { day } from './live';

// Mirrors GET /api/projects/{id}/graph (backend/app/graph.py, docs/GRAPH_SCHEMA.md).
type GraphNode = { id: string; type: string; label: string; status?: string; owner?: string; deadline?: string | null;
  assignee?: string; due_date?: string | null; start?: number; end?: number; member?: boolean; role?: string;
  needs_reassignment?: boolean; created_at?: string; source_type?: string };
type GraphEdge = { id: string; source: string; target: string; type: string; source_type?: string };
type DerivedRisk = { decision_id: string; derived_status: string; causes: { upstream_decision_id: string; upstream_status: string }[] };
type ProjectGraph = { nodes: GraphNode[]; edges: GraphEdge[]; derived_risk: DerivedRisk[]; impact?: { person_id?: string; decision_ids: string[] } };
const NODE_LIMIT = 300;

const OPEN = ['Active', 'At Risk', 'Blocked', 'Delayed'];
const short = (text: string, size = 38) => text.length > size ? `${text.slice(0, size - 1)}…` : text;
const seconds = (value: number | null | undefined) => value == null ? '—'
  : `${Math.floor(value / 60)}:${String(Math.floor(value % 60)).padStart(2, '0')}`;

export function LiveGraph({ projectId, isManager }: { projectId: string; isManager: boolean }) {
  const [graph, setGraph] = useState<ProjectGraph | null>(null);
  const [error, setError] = useState('');
  const [selected, setSelected] = useState<string | null>(null);
  const [impact, setImpact] = useState<string[] | null>(null);
  const [adding, setAdding] = useState(false);
  const [revision, setRevision] = useState(0);
  const [showEvidence, setShowEvidence] = useState(false);
  const [statusFilter, setStatusFilter] = useState('all');
  const [ownerFilter, setOwnerFilter] = useState('all');
  const [meetingFilter, setMeetingFilter] = useState('all');
  const [types, setTypes] = useState<string[]>(['Decision', 'Person', 'Task', 'Meeting', 'Dependency']);
  const [focus, setFocus] = useState<string | null>(null);
  const [depth, setDepth] = useState(1);
  const { openDecision } = useWorkspace();
  const container = useRef<HTMLDivElement>(null);
  const cy = useRef<Core | null>(null);

  useEffect(() => {
    setGraph(null); setError('');
    api<ProjectGraph>(`/api/projects/${encodeURIComponent(projectId)}/graph`).then(setGraph).catch(err => setError(err.message));
  }, [projectId, revision]);

  // REQ-51: large graphs open on open decisions and their direct neighbours.
  const limited = useRef(false);
  useEffect(() => {
    if (!graph || limited.current) return;
    limited.current = true;
    if (graph.nodes.filter(item => item.type !== 'Utterance').length > NODE_LIMIT) { setStatusFilter('Open'); setTypes(['Decision', 'Person', 'Task', 'Dependency']); }
  }, [graph]);

  const risk = useMemo(() => new Map((graph?.derived_risk || []).map(item => [`decision:${item.decision_id}`, item])), [graph]);
  const decisions = useMemo(() => (graph?.nodes || []).filter(node => node.type === 'Decision'), [graph]);

  // Filters (status, owner, meeting, node type) and focus on one decision's neighbourhood.
  const visible = useMemo(() => {
    if (!graph) return null;
    const keepTypes = new Set(showEvidence ? [...types, 'Utterance'] : types);
    let nodes = graph.nodes.filter(item => keepTypes.has(item.type));
    const ownerOf = new Map<string, string>(); const meetingOf = new Map<string, string>();
    for (const edge of graph.edges) {
      if (edge.type === 'OWNED_BY') ownerOf.set(edge.source, edge.target);
      if (edge.type === 'TAKEN_IN' || edge.type === 'DECIDED_IN') meetingOf.set(edge.source, edge.target);
    }
    const decisionOk = (item: GraphNode) => item.type !== 'Decision' || ((statusFilter === 'all' || (statusFilter === 'Open' ? OPEN.includes(item.status || '') : item.status === statusFilter || (statusFilter === 'Derived' && risk.has(item.id))))
      && (ownerFilter === 'all' || ownerOf.get(item.id) === ownerFilter) && (meetingFilter === 'all' || meetingOf.get(item.id) === meetingFilter));
    nodes = nodes.filter(decisionOk);
    if (statusFilter !== 'all') {
      // Keep only non-decision nodes that neighbour a remaining decision.
      const kept = new Set(nodes.filter(item => item.type === 'Decision').map(item => item.id));
      const near = new Set<string>();
      for (const edge of graph.edges) { if (kept.has(edge.source)) near.add(edge.target); if (kept.has(edge.target)) near.add(edge.source); }
      nodes = nodes.filter(item => item.type === 'Decision' || near.has(item.id));
    }
    let ids = new Set(nodes.map(item => item.id));
    let edges = graph.edges.filter(edge => ids.has(edge.source) && ids.has(edge.target));
    if (focus && ids.has(focus)) {
      let frontier = new Set([focus]); const keep = new Set([focus]);
      for (let level = 0; level < depth; level++) {
        const next = new Set<string>();
        for (const edge of edges) {
          if (frontier.has(edge.source) && !keep.has(edge.target)) next.add(edge.target);
          if (frontier.has(edge.target) && !keep.has(edge.source)) next.add(edge.source);
        }
        next.forEach(id => keep.add(id)); frontier = next;
      }
      nodes = nodes.filter(item => keep.has(item.id)); ids = keep;
      edges = edges.filter(edge => keep.has(edge.source) && keep.has(edge.target));
    }
    // Statuses and labels stay usable only up to a few hundred nodes; beyond that ask for a filter.
    const tooMany = nodes.length > NODE_LIMIT;
    return { nodes, edges, tooMany, total: nodes.length };
  }, [graph, types, showEvidence, statusFilter, ownerFilter, meetingFilter, focus, depth, risk]);

  useEffect(() => {
    if (!graph || !visible || visible.tooMany || !container.current) return;
    const instance = cytoscape({
      container: container.current,
      elements: [
        // Fixed starting positions (sorted by id) make the force layout repeatable between visits.
        ...visible.nodes.slice().sort((a, b) => a.id.localeCompare(b.id)).map((node, index, all) => ({
          data: { id: node.id, label: short(node.label, node.type === 'Utterance' ? 30 : 38),
            type: node.type, status: node.status || '', risk: risk.has(node.id) ? 'yes' : 'no' },
          position: { x: 300 * Math.cos((2 * Math.PI * index) / all.length), y: 300 * Math.sin((2 * Math.PI * index) / all.length) } })),
        ...visible.edges.map(edge => ({ data: { id: edge.id, source: edge.source, target: edge.target, label: edge.type, type: edge.type } })),
      ],
      style: [
        { selector: 'node', style: { label: 'data(label)', 'font-size': 14, 'text-wrap': 'wrap', 'text-max-width': '150px',
          'text-valign': 'bottom', 'text-margin-y': 4, color: '#24332a', width: 30, height: 30, 'background-color': '#6b8f7a' } },
        { selector: 'node[type = "Decision"]', style: { shape: 'round-rectangle', width: 46, height: 30, 'font-size': 16, 'font-weight': 600, 'background-color': '#2f7d5b' } },
        { selector: 'node[status = "Blocked"], node[status = "Cancelled"], node[status = "Superseded"]', style: { 'background-color': '#b5483b' } },
        { selector: 'node[status = "Completed"]', style: { 'background-color': '#7a8a80' } },
        { selector: 'node[risk = "yes"]', style: { 'border-width': 4, 'border-color': '#d99a1e' } },
        { selector: 'node[type = "Person"]', style: { shape: 'ellipse', 'background-color': '#3d6fa8' } },
        { selector: 'node[type = "Meeting"]', style: { shape: 'diamond', 'background-color': '#5a5f8f' } },
        { selector: 'node[type = "Task"]', style: { shape: 'tag', 'background-color': '#4f8fa0' } },
        { selector: 'node[type = "Dependency"]', style: { shape: 'hexagon', 'background-color': '#c0762b' } },
        { selector: 'node[risk = "yes"]', style: { 'border-style': 'dashed' } },
        { selector: 'node[type = "Utterance"]', style: { shape: 'ellipse', width: 12, height: 12, 'background-color': '#b8c4bc', 'font-size': 8 } },
        { selector: 'edge', style: { width: 1.5, 'line-color': '#a9b8ae', 'target-arrow-color': '#a9b8ae', 'target-arrow-shape': 'triangle',
          'curve-style': 'bezier', 'font-size': 11, color: '#6d7d72', 'text-rotation': 'autorotate' } },
        { selector: 'edge[type = "DEPENDS_ON"]', style: { width: 3, label: 'depends on', color: '#a35f1c', 'line-color': '#c0762b', 'target-arrow-color': '#c0762b' } },
        { selector: 'edge:selected', style: { label: 'data(label)' } },
        { selector: '.impact', style: { 'border-width': 4, 'border-color': '#7c3aed' } },
        { selector: ':selected', style: { 'overlay-opacity': 0.15, 'overlay-color': '#2f7d5b' } },
      ],
      layout: { name: 'cose', animate: false, padding: 40, nodeDimensionsIncludeLabels: true, nodeRepulsion: () => 400000,
        idealEdgeLength: () => 100, gravity: 0.35, componentSpacing: 90, numIter: 2500, randomize: false },
      wheelSensitivity: 0.3,
    });
    instance.on('tap', 'node, edge', event => setSelected(event.target.id()));
    instance.on('tap', event => { if (event.target === instance) setSelected(null); });
    // The layout runs synchronously in the constructor; keep labels readable on large graphs.
    instance.fit(undefined, 30);
    const floor = instance.width() < 600 ? 0.45 : 0.65;
    if (instance.zoom() < floor) {
      instance.zoom(floor);
      instance.center();
    }
    cy.current = instance;
    return () => { instance.destroy(); cy.current = null; };
  }, [graph, risk, visible]);

  useEffect(() => {
    cy.current?.elements().unselect();
    const element = selected ? cy.current?.getElementById(selected) : undefined;
    if (element?.length) { element.select(); cy.current?.animate({ center: { eles: element } }, { duration: 250 }); }
  }, [selected]);

  useEffect(() => {
    cy.current?.nodes().removeClass('impact');
    impact?.forEach(id => cy.current?.getElementById(id).addClass('impact'));
  }, [impact]);

  const node = graph?.nodes.find(item => item.id === selected);
  const edge = graph?.edges.find(item => item.id === selected);

  async function runDecisionImpact(decisionKey: string) {
    try {
      const result = await api<ProjectGraph>(`/api/projects/${encodeURIComponent(projectId)}/graph?decision_id=${encodeURIComponent(decisionKey.replace('decision:', ''))}`);
      setImpact(result.impact?.decision_ids || []);
    } catch (err) { setError((err as Error).message); }
  }

  async function runImpact(personId: string) {
    try {
      const result = await api<ProjectGraph>(`/api/projects/${encodeURIComponent(projectId)}/graph?person_id=${encodeURIComponent(personId)}`);
      setImpact(result.impact?.decision_ids || []);
    } catch (err) { setError((err as Error).message); }
  }

  async function removeDependency(target: GraphEdge) {
    const [downstream, upstream] = [target.source.replace('decision:', ''), target.target.replace('decision:', '')];
    try {
      await api(`/api/projects/${encodeURIComponent(projectId)}/dependencies?upstream_decision_id=${upstream}&downstream_decision_id=${downstream}`, { method: 'DELETE' });
      setSelected(null); setRevision(v => v + 1);
    } catch (err) { setError((err as Error).message); }
  }

  if (error && !graph) return <section className="panel padded-panel"><p className="form-error">{error}</p></section>;
  if (!graph) return <div className="loading"><LoaderCircle className="spin" />Loading the project graph…</div>;

  return <>
    <section className="page-heading"><div><h1>Knowledge graph</h1><p>Decisions, owners, tasks, meetings and evidence saved in this project. Derived risk is shown, never stored.</p></div>
      {isManager && decisions.length > 1 && <button className="secondary" onClick={() => setAdding(true)}><Plus size={16} />Add dependency</button>}</section>
    {error && <p className="form-error">{error}</p>}
    {!decisions.length ? <section className="panel padded-panel empty-state"><Network size={28} /><h3>No decisions yet</h3><p>Record decisions in a meeting's Decisions tab; they appear here with their owners, tasks and evidence.</p></section> :
    <div className="graph-layout">
      <section className="panel graph-panel">
        <div className="graph-toolbar"><span className="subtle-chip live-chip">LIVE · {decisions.length} decisions · {graph.edges.filter(e => e.type === 'DEPENDS_ON').length} dependencies</span>
          <span className="graph-toolbar-actions"><label className="graph-evidence-toggle"><input type="checkbox" checked={showEvidence} onChange={e => setShowEvidence(e.target.checked)} />Show evidence statements</label>
          {impact && <button className="secondary compact" onClick={() => setImpact(null)}><X size={14} />Clear impact</button>}</span></div>
        <div className="graph-filters product-filters">
          <select aria-label="Filter by decision status" value={statusFilter} onChange={e => setStatusFilter(e.target.value)}><option value="all">All statuses</option><option value="Open">Open decisions</option><option value="Derived">Derived At Risk</option>{['Active', 'At Risk', 'Blocked', 'Delayed', 'Completed', 'Cancelled', 'Superseded'].map(item => <option key={item}>{item}</option>)}</select>
          <select aria-label="Filter by owner" value={ownerFilter} onChange={e => setOwnerFilter(e.target.value)}><option value="all">All owners</option>{graph.nodes.filter(item => item.type === 'Person').map(item => <option key={item.id} value={item.id}>{item.label}</option>)}</select>
          <select aria-label="Filter by meeting" value={meetingFilter} onChange={e => setMeetingFilter(e.target.value)}><option value="all">All meetings</option>{graph.nodes.filter(item => item.type === 'Meeting').map(item => <option key={item.id} value={item.id}>{short(item.label, 50)}</option>)}</select>
          {['Person', 'Task', 'Meeting', 'Dependency'].map(type => <label key={type} className="checkbox-label"><input type="checkbox" checked={types.includes(type)} onChange={e => setTypes(e.target.checked ? [...types, type] : types.filter(item => item !== type))} />{type === 'Dependency' ? 'Dependencies' : `${type}s`}</label>)}
          {focus && <span className="subtle-chip">Focused · depth <select aria-label="Focus depth" value={depth} onChange={e => setDepth(Number(e.target.value))}>{[1, 2, 3].map(n => <option key={n}>{n}</option>)}</select><button className="text-action" onClick={() => setFocus(null)}>Show all</button></span>}
        </div>
        {visible?.tooMany ? <div className="padded-panel empty-state"><Network size={26} /><h3>{visible.total} nodes match</h3><p>The graph shows at most {NODE_LIMIT} nodes so it stays readable. Narrow it with a status, owner or meeting filter, hide a node type, or focus on one decision.</p></div>
          : <div className="live-graph-canvas" ref={container} role="img" aria-label="Project decision graph" />}
        <label className="graph-record-picker"><span>Select a record</span><select value={node ? node.id : ''} onChange={e => setSelected(e.target.value || null)}>
          <option value="">—</option>
          {['Decision', 'Person', 'Task', 'Meeting'].map(type => <optgroup key={type} label={type}>{graph.nodes.filter(item => item.type === type)
            .map(item => <option key={item.id} value={item.id}>{short(item.label, 70)}{item.status ? ` (${item.status})` : ''}</option>)}</optgroup>)}
        </select></label>
        <div className="graph-footer"><div className="graph-legend"><span><i className="green" />Decision</span><span><i className="amber" />Derived risk</span><span><i className="blue" />Person / task / meeting</span></div>
          <div className="zoom-controls"><button aria-label="Fit graph" onClick={() => cy.current?.fit(undefined, 30)}><Maximize2 size={15} /></button></div></div>
      </section>
      <aside className="panel graph-inspector"><div className="panel-heading"><h2>Record context</h2><Network size={17} /></div><div className="padded-panel">
        {node ? <>
          <span className="eyebrow">{node.type.toUpperCase()}</span><h3>{node.label}</h3>
          {node.type === 'Decision' && <>
            <p className="inline-explanation">Status <strong>{node.status}</strong> · Owner {node.owner || 'Unassigned'}{node.deadline ? ` · Due ${day(node.deadline)}` : ''}</p>
            {risk.get(node.id) && <p className="inline-explanation derived-note">Derived At Risk: depends on {risk.get(node.id)!.causes.map(cause => {
              const upstream = graph.nodes.find(item => item.id === `decision:${cause.upstream_decision_id}`);
              return `"${short(upstream?.label || cause.upstream_decision_id, 50)}" (${cause.upstream_status})`;
            }).join(', ')}. The stored status is unchanged.</p>}
            <div className="form-buttons"><button className="secondary compact" onClick={() => openDecision(node.id.replace('decision:', ''))}>Open decision record</button><button className="secondary compact" onClick={() => { setFocus(node.id); }}>Focus here</button><button className="secondary compact" onClick={() => void runDecisionImpact(node.id)}><Network size={14} />What depends on this?</button></div>
            {impact && <p className="inline-explanation">{impact.length ? `${impact.length} open decision${impact.length === 1 ? '' : 's'} downstream (highlighted).` : 'No open decision depends on this one.'}</p>}
            <h4 className="small-heading"><History size={14} /> History</h4>
            <DecisionHistory decisionId={node.id.replace('decision:', '')} />
          </>}
          {node.type === 'Person' && <>
            <p className="inline-explanation">{node.member ? `Project ${node.role === 'manager' ? 'Manager' : 'member'}` : 'Named in a record; not a project member'}</p>
            <button className="secondary" onClick={() => void runImpact(node.id)}><Network size={14} />If unavailable, what is affected?</button>
            {impact && <p className="inline-explanation">{impact.length ? `${impact.length} open decision${impact.length === 1 ? '' : 's'} affected (highlighted): ${impact.map(id => short(graph.nodes.find(item => item.id === id)?.label || id, 40)).join('; ')}`
              : 'No open decisions depend on this person.'}</p>}
          </>}
          {node.type === 'Dependency' && <p className="inline-explanation">A named dependency stated in a meeting that does not match a recorded decision.</p>}
          {node.type === 'Task' && <p className="inline-explanation">Status {node.status} · {node.assignee || 'Unassigned'}{node.due_date ? ` · Due ${day(node.due_date)}` : ''}</p>}
          {node.type === 'Utterance' && <p className="inline-explanation">Evidence at {seconds(node.start)}–{seconds(node.end)}</p>}
          {node.type === 'Meeting' && <p className="inline-explanation">Added {node.created_at ? new Date(node.created_at).toLocaleDateString() : ''} · {node.source_type === 'text' ? 'Imported transcript' : 'Recording'}</p>}
        </> : edge ? <>
          <span className="eyebrow">RELATIONSHIP</span><h3>{edge.type}</h3>
          <p className="inline-explanation">{short(graph.nodes.find(item => item.id === edge.source)?.label || '', 60)} → {short(graph.nodes.find(item => item.id === edge.target)?.label || '', 60)}</p>
          {edge.type === 'DEPENDS_ON' && isManager && <button className="secondary" onClick={() => void removeDependency(edge)}><Trash2 size={14} />Remove dependency</button>}
        </> : <p className="inline-explanation">Select a node or relationship. Decisions with an amber outline carry a derived At Risk warning from a Blocked, Cancelled or Superseded upstream decision.</p>}
      </div></aside>
    </div>}
    {adding && <DependencyDialog projectId={projectId} decisions={decisions} close={() => setAdding(false)} saved={() => { setAdding(false); setRevision(v => v + 1); }} />}
  </>;
}

function DependencyDialog({ projectId, decisions, close, saved }: { projectId: string; decisions: GraphNode[]; close: () => void; saved: () => void }) {
  const open = decisions.filter(item => OPEN.includes(item.status || ''));
  const [downstream, setDownstream] = useState(open[0]?.id || '');
  const [upstream, setUpstream] = useState(decisions.find(item => item.id !== open[0]?.id)?.id || '');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  async function submit(event: FormEvent) {
    event.preventDefault(); setBusy(true); setError('');
    try {
      await api(`/api/projects/${encodeURIComponent(projectId)}/dependencies`, jsonBody('POST', {
        upstream_decision_id: upstream.replace('decision:', ''), downstream_decision_id: downstream.replace('decision:', '') }));
      saved();
    } catch (err) { setError((err as Error).message); } finally { setBusy(false); }
  }
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => { const element = ref.current; element?.showModal(); return () => element?.close(); }, []);
  return <dialog ref={ref} className="product-dialog" aria-labelledby="dependency-title" onCancel={e => { e.preventDefault(); close(); }}>
    <div className="dialog-heading"><div><div className="eyebrow">DECISION GRAPH</div><h2 id="dependency-title">Add a dependency</h2></div><button className="icon-button" aria-label="Close" onClick={close}><X size={20} /></button></div>
    <form className="preview-form" onSubmit={submit}>
      <label>Decision<select value={downstream} onChange={e => setDownstream(e.target.value)}>{open.map(item => <option key={item.id} value={item.id}>{short(item.label, 70)}</option>)}</select></label>
      <label>Depends on<select value={upstream} onChange={e => setUpstream(e.target.value)}>{decisions.filter(item => item.id !== downstream).map(item => <option key={item.id} value={item.id}>{short(item.label, 70)} ({item.status})</option>)}</select></label>
      <p className="form-explanation">Cycles are rejected. The change is recorded in the project audit log.</p>
      {error && <p className="form-error" role="alert">{error}</p>}
      <div className="dialog-actions"><button type="button" className="secondary" onClick={close}>Cancel</button><button className="primary" disabled={busy || !upstream || !downstream}>{busy ? 'Saving…' : 'Add dependency'}</button></div>
    </form>
  </dialog>;
}
