// Live project screens backed by the API: dashboard, decisions, tasks, alerts, review queue and settings.
import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import { ArrowLeft, ArrowRight, ArrowUpRight, Bell, CalendarDays, Check, CheckCheck, ChevronRight, CircleAlert, CircleHelp, ClipboardList, Database, FileText, GitBranch, Link2, LoaderCircle, Network, Pencil, Plus, RefreshCw, Search, ShieldCheck, Trash2, UserRound, X } from 'lucide-react';
import { api, background, jsonBody } from './api';
import type { User } from './auth';
import { AssigneeField, ReassignmentFlag, type Assignment, type Member } from './team';
import { useViewState, useWorkspace } from './workspace';
import './live.css';

export const DECISION_STATUSES = ['Active', 'At Risk', 'Blocked', 'Delayed', 'Completed', 'Cancelled', 'Superseded'] as const;
export const TASK_STATUSES = ['To Do', 'In Progress', 'Blocked', 'Completed', 'Cancelled'] as const;
const FINAL = ['Completed', 'Cancelled', 'Superseded'];

export type Cause = { upstream_decision_id: string; upstream_status: string; upstream_text?: string | null };
export type DecisionView = {
  id: string; meeting_id: string; text: string; owner: string; owner_user_id: string | null; deadline: string | null;
  reason: string | null; status: string; effective_status: string; derived: boolean; derived_causes: Cause[];
  overdue: boolean; unassigned: boolean; evidence_text: string; evidence_start: number | null; evidence_segment_id: number;
  meeting_title?: string; meeting_date?: string; owner_flag: string | null; deadline_unclear: number; deadline_text: string | null;
  confidence: number | null; source: string; replacement_id: string | null; needs_reassignment: number;
  last_update?: string; task_count?: number; extraction_model?: string | null; created_at: string;
};
export type TaskView = {
  id: string; project_id: string; meeting_id: string | null; decision_id: string | null; title: string; description: string;
  assignee: string; assignee_user_id: string | null; needs_reassignment: number; due_date: string | null;
  status: typeof TASK_STATUSES[number]; source: string; meeting_ids: string[]; decision_text?: string | null;
  decision_status?: string | null; created_at: string; updated_at: string;
};
type HistoryRow = {
  id: string; change_type: string; previous_status: string | null; new_status: string | null; previous_owner: string | null;
  new_owner: string | null; previous_deadline: string | null; new_deadline: string | null; actor_name: string | null;
  reason: string | null; created_at: string; quote: string | null; evidence_start: number | null; confidence: number | null;
  meeting_id: string | null; meeting_title: string | null; source_type: string | null;
};
type Evidence = { id: string; meeting_id: string; segment_id: number; evidence_type: string; quote: string; start_seconds: number | null; confidence: number | null; created_at: string; meeting_title?: string };
type Related = { id: string; text: string; status: string; source_type: string };
type DecisionDetailData = {
  decision: DecisionView; viewer_role: 'manager' | 'member'; meeting: { id: string; title: string; source_type: string };
  history: HistoryRow[]; evidence: Evidence[]; tasks: TaskView[]; upstream: Related[]; downstream: Related[];
  dependency_targets: { id: string; target: string; quote?: string }[]; replacement: DecisionView | null; replaces: DecisionView[];
  review_items: ReviewItem[];
};
export type ReviewItem = {
  id: string; project_id: string; review_type: string; status: string; reason: string; decision_id: string | null;
  task_id: string | null; meeting_id: string | null; segment_id: number | null; suggestion: Record<string, unknown> | null;
  confidence: number | null; current_status: string | null; suggested_status: string | null; outdated: boolean;
  decision_text: string | null; decision_status: string | null; task_title: string | null; meeting_title: string | null;
  statement: string | null; statement_start: number | null; statement_speaker: string | null; created_at: string;
  resolved_by_name: string | null; resolved_at: string | null; resolution_note: string | null;
};
type Alert = {
  id: string; alert_type: string; reason: string; severity: string; decision_id: string | null; task_id: string | null;
  derived: number; created_at: string; updated_at: string; read_at: string | null; decision_text: string | null;
  decision_status: string | null; task_title: string | null; evidence_quote: string | null; evidence_start: number | null;
  evidence_meeting_id: string | null;
};
type Dashboard = {
  total: number; counts: Record<string, number>; overdue: number; unassigned: number; derived_at_risk: number;
  open_review_items: number; unread_alerts: number; recent_alerts: Alert[]; attention: DecisionView[]; recent_decisions: DecisionView[];
  meetings: { total: number; processing: number; awaiting_mapping: number; extraction_pending: number };
  tasks: { total: number; open: number; overdue: number; mine: number };
};

export const clock = (value: number | null | undefined) => {
  if (value === null || value === undefined) return '—';
  const n = Math.floor(value);
  return n >= 3600 ? `${Math.floor(n / 3600)}:${String(Math.floor(n / 60) % 60).padStart(2, '0')}:${String(n % 60).padStart(2, '0')}` : `${Math.floor(n / 60)}:${String(n % 60).padStart(2, '0')}`;
};
export const day = (value: string | null | undefined) => value ? new Intl.DateTimeFormat(undefined, { day: 'numeric', month: 'short', year: 'numeric' }).format(new Date(value.length === 10 ? `${value}T12:00:00` : value)) : '—';
// Alert reasons stored before dates were formatted carry ISO dates: show them like every other date.
const readable = (text: string | null | undefined) => (text || '').replace(/\b\d{4}-\d{2}-\d{2}\b/g, value => day(value));
const stamp = (value: string) => new Date(value).toLocaleString(undefined, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
const assignmentOf = (userId: string | null, name: string | null): Assignment => ({ userId, name: name && name !== 'Unassigned' ? name : '' });
const assignmentPayload = (value: Assignment) => value.userId ? { user_id: value.userId, name: value.name } : { user_id: null, name: value.name.trim() || 'Unassigned' };
const reviewLabels: Record<string, string> = {
  low_confidence_link: 'Low-confidence link', disallowed_transition: 'Transition not allowed', manual_conflict: 'Manual conflict',
  uncertain_owner: 'Owner confirmation', invalid_model_output: 'Model output failed', relink_dependants: 'Relink dependants', task_update: 'Task update', possible_decision: 'Possible decision',
};

export function StatusPill({ value, derived = false, title }: { value: string; derived?: boolean; title?: string }) {
  return <span title={title} className={`state-pill state-${value.toLowerCase().replaceAll(' ', '-')}${derived ? ' derived-pill' : ''}`}><i />{value}{derived && <GitBranch size={11} aria-label="Derived from an upstream dependency" />}</span>;
}

export function Help({ text }: { text: string }) {
  return <span className="help-tip" tabIndex={0}><CircleHelp size={14} aria-hidden="true" /><span className="help-bubble" role="tooltip">{text}</span></span>;
}

function Heading({ eyebrow, title, description, children, help }: { eyebrow: string; title: string; description: string; children?: ReactNode; help?: string }) {
  return <section className="page-heading product-heading"><div><div className="eyebrow">{eyebrow}</div><div className="heading-title"><h1>{title}</h1>{help && <Help text={help} />}</div><p>{description}</p></div><div className="heading-actions">{children}</div></section>;
}

function Empty({ title, description, icon = <GitBranch size={27} /> }: { title: string; description: string; icon?: ReactNode }) {
  return <div className="unconnected"><span className="empty-node">{icon}</span><h3>{title}</h3><p>{description}</p></div>;
}

function useLoad<T>(url: string | null, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState('');
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    if (!url) return;
    let alive = true;
    api<T>(url).then(result => { if (alive) { setData(result); setError(''); } }).catch(problem => { if (alive) setError((problem as Error).message); });
    return () => { alive = false; };
  }, [url, revision, ...deps]);
  const reload = useCallback(() => setRevision(value => value + 1), []);
  return { data, error, reload, setData };
}

function useMembers(projectId: string | null | undefined) {
  return useLoad<Member[]>(projectId ? `/api/projects/${projectId}/members` : null).data || [];
}

// When an item changes elsewhere (review accepted, status changed), screens reload.
export const announce = () => window.dispatchEvent(new Event('tracking-changed'));
function useTrackingChanged(reload: () => void) {
  useEffect(() => { window.addEventListener('tracking-changed', reload); return () => window.removeEventListener('tracking-changed', reload); }, [reload]);
}

function Dialog({ title, eyebrow, children, close, wide = false }: { title: string; eyebrow: string; children: ReactNode; close: () => void; wide?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => { const element = ref.current; element?.showModal(); return () => element?.close(); }, []);
  return <dialog ref={ref} className={`product-dialog${wide ? ' wide-dialog' : ''}`} onCancel={event => { event.preventDefault(); close(); }}>
    <div className="dialog-heading"><div><div className="eyebrow">{eyebrow}</div><h2>{title}</h2></div><button type="button" className="icon-button" aria-label="Close" onClick={close}><X size={20} /></button></div>{children}
  </dialog>;
}

// ----- Overview / dashboard (UC-11) -----------------------------------------------------

type OverviewProps = { user: User; projectId: string | null; projectName?: string; upload: () => void; openMeeting: (id: string) => void; recentMeetings: { id: string; title: string; status: string; created_at: string; meeting_date?: string | null; pipeline_label?: string }[] };

export function LiveOverview({ user, projectId, projectName, upload, openMeeting, recentMeetings }: OverviewProps) {
  const { navigate, openDecision } = useWorkspace();
  const { data, error, reload } = useLoad<Dashboard>(projectId ? `/api/projects/${projectId}/dashboard` : null);
  useTrackingChanged(reload);
  useEffect(() => { const timer = setInterval(reload, 30000); return () => clearInterval(timer); }, [reload]);
  const [, setStatusFilter] = useViewState<string[]>('decisions.statuses', []);
  const openFiltered = (status: string[]) => { setStatusFilter(status); navigate('decisions'); };
  if (!projectId) return <Empty title="Create or join a project" description="Decisions, tasks and alerts belong to a project." />;
  const tiles: [string, number | undefined, string[]][] = [
    ['Total decisions', data?.total, []], ['Active', data?.counts.Active, ['Active']], ['At Risk', data?.counts['At Risk'], ['At Risk']],
    ['Blocked', data?.counts.Blocked, ['Blocked']], ['Delayed', data?.counts.Delayed, ['Delayed']], ['Completed', data?.counts.Completed, ['Completed']],
    ['Cancelled', data?.counts.Cancelled, ['Cancelled']], ['Superseded', data?.counts.Superseded, ['Superseded']], ['Overdue', data?.overdue, ['Overdue']], ['Unassigned', data?.unassigned, ['Unassigned']],
  ];
  return <>
    <Heading eyebrow={projectName ? projectName.toUpperCase() : 'PROJECT'} title="Overview" description={`Welcome back, ${user.name.split(' ')[0]}. Decision health across every meeting in this project.`} help="Counts use the status people see: an Active decision whose upstream dependency is Blocked, Cancelled or Superseded counts as At Risk (derived)." />
    {error && <p className="error-banner" role="alert">{error}</p>}
    <section className="metric-grid live-metrics">{tiles.map(([label, value, filter]) => <button className={`metric metric-${label.toLowerCase().replaceAll(' ', '-')}`} key={label} onClick={() => openFiltered(filter)}><div><span>{label}</span></div><strong>{value ?? '—'}</strong></button>)}</section>
    <div className="overview-work-grid">
      <section className="panel overview-attention"><div className="panel-heading"><h2>Needs attention</h2><span className="caption">{data ? `${data.attention.length} decisions` : ''}</span></div>
        {!data ? <div className="loading"><LoaderCircle className="spin" />Loading…</div> : data.attention.length ? <div className="attention-list">{data.attention.map(item => <button key={item.id} onClick={() => openDecision(item.id)}><span className={`attention-symbol ${item.overdue ? 'amber' : ''}`}><CircleAlert size={18} /></span><span><strong>{item.text}</strong><small>{item.overdue ? `Deadline ${day(item.deadline)} passed` : item.derived ? `Upstream: ${item.derived_causes[0]?.upstream_text || 'dependency'} is ${item.derived_causes[0]?.upstream_status}` : `${item.owner} · ${item.meeting_title}`}</small></span><StatusPill value={item.effective_status} derived={item.derived} />{item.overdue && <StatusPill value="Overdue" />}<ChevronRight size={14} /></button>)}</div> : <Empty title="Nothing needs attention" description="No decision is At Risk, Blocked, Delayed or overdue." icon={<Check size={24} />} />}
        <button className="panel-bottom-link" onClick={() => navigate('review')}>Review queue · {data?.open_review_items ?? 0} open<ArrowRight size={15} /></button></section>
      <section className="panel"><div className="panel-heading"><h2>Recent alerts</h2><button className="text-action" onClick={() => navigate('alerts')}>All alerts ({data?.unread_alerts ?? 0} unread)<ArrowRight size={14} /></button></div>
        {data && data.recent_alerts.length ? <div className="compact-alerts">{data.recent_alerts.map(alert => <button key={alert.id} className={alert.read_at ? '' : 'unread'} onClick={() => alert.decision_id ? openDecision(alert.decision_id) : navigate('alerts')}><StatusPill value={alert.alert_type} derived={Boolean(alert.derived)} /><span><strong>{alert.decision_text || alert.task_title}</strong><small>{readable(alert.reason)}</small></span></button>)}</div> : <p className="padded-panel caption">No alerts yet.</p>}</section>
    </div>
    <div className="overview-work-grid">
      <section className="panel recent-meetings"><div className="panel-heading"><h2>Recent meetings</h2><button className="text-action" onClick={() => navigate('meetings')}>All meetings<ArrowRight size={14} /></button></div>
        {recentMeetings.length ? <div>{recentMeetings.slice(0, 5).map(meeting => <button className="recent-meeting-row" key={meeting.id} onClick={() => openMeeting(meeting.id)}><span className="recent-audio"><FileText size={19} /></span><span><strong>{meeting.title}</strong><small>{day(meeting.meeting_date || meeting.created_at)}</small></span><span className="pipeline-chip">{meeting.pipeline_label || meeting.status}</span><ChevronRight size={16} /></button>)}</div> : <div className="first-meeting"><h3>Add your first meeting</h3><p>Upload a recording or import a transcript.</p><button className="primary" onClick={upload}><Plus size={16} />New meeting</button></div>}
        {data && (data.meetings.awaiting_mapping > 0 || data.meetings.extraction_pending > 0 || data.meetings.processing > 0) && <p className="caption padded-panel">{data.meetings.processing} processing · {data.meetings.awaiting_mapping} awaiting speaker mapping · {data.meetings.extraction_pending} waiting for the local model</p>}</section>
      <section className="panel"><div className="panel-heading"><h2>Tasks</h2><button className="text-action" onClick={() => navigate('tasks')}>All tasks<ArrowRight size={14} /></button></div>
        <dl className="settings-rows padded-panel"><div><dt>Open tasks</dt><dd>{data?.tasks.open ?? '—'}</dd></div><div><dt>Assigned to you</dt><dd>{data?.tasks.mine ?? '—'}</dd></div><div><dt>Past due</dt><dd>{data?.tasks.overdue ?? '—'}</dd></div><div><dt>Derived At Risk decisions</dt><dd>{data?.derived_at_risk ?? '—'}</dd></div></dl></section>
    </div>
  </>;
}

// ----- Decisions list (UC-11 search/filter) ------------------------------------------

export function LiveDecisions({ projectId, isManager }: { projectId: string | null; isManager: boolean }) {
  const { openDecision } = useWorkspace();
  const members = useMembers(projectId);
  const [query, setQuery] = useViewState('decisions.query', '');
  const [statuses, setStatuses] = useViewState<string[]>('decisions.statuses', []);
  const [owner, setOwner] = useViewState('decisions.owner', '');
  const [dateField, setDateField] = useViewState('decisions.dateField', 'deadline');
  const [from, setFrom] = useViewState('decisions.from', '');
  const [to, setTo] = useViewState('decisions.to', '');
  const [debounced, setDebounced] = useState(query);
  useEffect(() => { const timer = setTimeout(() => setDebounced(query), 250); return () => clearTimeout(timer); }, [query]);
  const params = new URLSearchParams({ q: debounced, owner, status: statuses.join(','), date_field: dateField });
  if (from) params.set('date_from', from);
  if (to) params.set('date_to', to);
  const { data, error, reload } = useLoad<DecisionView[]>(projectId ? `/api/projects/${projectId}/decisions?${params}` : null);
  useTrackingChanged(reload);
  const toggle = (status: string) => setStatuses(statuses.includes(status) ? statuses.filter(item => item !== status) : [...statuses, status]);
  const filtered = Boolean(debounced || owner || statuses.length || from || to);
  if (!projectId) return <Empty title="Create or join a project" description="Decisions belong to a project." />;
  return <>
    <Heading eyebrow="DECISION MEMORY" title="Decisions" description="Every decision across this project's meetings, with its owner, deadline, status and evidence." help="Search looks in decision text, reasons, owners and evidence quotes. Filters combine. Overdue is a flag on an open decision whose deadline has passed; it is not a status." />
    <section className="panel">
      <div className="product-filters"><label className="search"><Search size={16} /><input aria-label="Search decisions" placeholder="Search decisions, reasons, evidence…" value={query} onChange={event => setQuery(event.target.value)} /></label>
        <select aria-label="Filter decision owner" value={owner} onChange={event => setOwner(event.target.value)}><option value="">All owners</option><option value="Unassigned">Unassigned</option>{members.map(member => <option key={member.user_id} value={member.user_id}>{member.name}</option>)}</select></div>
      <div className="status-filter" role="group" aria-label="Filter by status">{[...DECISION_STATUSES, 'Overdue', 'Derived'].map(status => <button key={status} aria-pressed={statuses.includes(status)} className={statuses.includes(status) ? 'filter active' : 'filter'} onClick={() => toggle(status)}>{status}</button>)}</div>
      <div className="register-subfilters"><label>Date <select aria-label="Date field" value={dateField} onChange={event => setDateField(event.target.value)}><option value="deadline">Deadline</option><option value="meeting">Meeting date</option><option value="updated">Last update</option></select></label><label>From <input type="date" aria-label="From date" value={from} onChange={event => setFrom(event.target.value)} /></label><label>To <input type="date" aria-label="To date" value={to} onChange={event => setTo(event.target.value)} /></label>{filtered && <button className="text-action" onClick={() => { setQuery(''); setStatuses([]); setOwner(''); setFrom(''); setTo(''); }}>Clear filters</button>}<span>{data ? `${data.length} shown` : ''}</span></div>
      {error && <p className="error-banner" role="alert">{error}</p>}
      {!data ? <div className="loading"><LoaderCircle className="spin" />Loading decisions…</div> : data.length ? <div className="table-wrap"><table className="decision-table"><thead><tr><th>DECISION / SOURCE</th><th>OWNER</th><th>DEADLINE</th><th>STATUS</th><th>EVIDENCE</th><th><span className="sr-only">Open</span></th></tr></thead><tbody>
        {data.map(item => <tr key={item.id} className={item.derived ? 'derived-row' : ''}><td><button className="record-link" onClick={() => openDecision(item.id)}><strong>{item.text}</strong><small>{item.meeting_title} · {day(item.meeting_date)}{item.source === 'extracted' ? ' · Extracted' : item.source === 'review' ? ' · Confirmed in review' : ' · Manual'}</small></button></td>
          <td><span className={`person-chip ${item.unassigned ? 'unassigned' : ''}`}><UserRound size={13} />{item.owner || 'Unassigned'}</span>{item.owner_flag && item.owner_flag !== 'vague' && <small className="cell-caption">Owner unconfirmed</small>}{item.needs_reassignment ? <ReassignmentFlag /> : null}</td>
          <td><span className={item.overdue ? 'overdue-date' : ''}>{item.deadline ? day(item.deadline) : item.deadline_unclear ? 'Not clear' : '—'}</span>{item.overdue && <span className="overdue-text">Overdue</span>}{item.deadline_unclear ? <small className="cell-caption" title={item.deadline_text || ''}>Deadline not clear</small> : null}</td>
          <td><StatusPill value={item.effective_status} derived={item.derived} title={item.derived ? `Stored status ${item.status}; At Risk because an upstream decision is ${item.derived_causes[0]?.upstream_status}` : undefined} /></td>
          <td><button className="evidence-link" onClick={() => openDecision(item.id)}><FileText size={14} />{clock(item.evidence_start)}<ArrowUpRight size={12} /></button></td>
          <td><button className="icon-button" aria-label={`Open ${item.text}`} onClick={() => openDecision(item.id)}><ChevronRight size={16} /></button></td></tr>)}
      </tbody></table></div> : <Empty title={filtered ? 'No matching decisions' : 'No decisions yet'} description={filtered ? 'Try another search term or remove a filter.' : isManager ? 'Process a meeting: decisions are extracted locally after transcription and speaker mapping.' : 'Decisions appear here when a Project Manager processes a meeting.'} />}
    </section>
    <div className="status-legend">{DECISION_STATUSES.map(status => <StatusPill value={status} key={status} />)}<StatusPill value="At Risk" derived /><span className="caption">dashed = derived from a dependency</span></div>
  </>;
}

// ----- Decision detail (UC-07) ------------------------------------------------------

export function DecisionRecord({ id, close }: { id: string; close: () => void }) {
  const { openDecision, openTask, openMeetingAt, navigate } = useWorkspace();
  const { data, error, reload } = useLoad<DecisionDetailData>(`/api/decisions/${id}`, [id]);
  useTrackingChanged(reload);
  const [editing, setEditing] = useState(false);
  const [changing, setChanging] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [tab, setTab] = useState('Timeline');
  if (error) return <div className="padded-panel"><p className="error-banner" role="alert">{error}</p><button className="secondary" onClick={close}>Close</button></div>;
  if (!data) return <div className="loading"><LoaderCircle className="spin" />Loading decision…</div>;
  const d = data.decision; const manager = data.viewer_role === 'manager';
  return <>
    <div className="drawer-record-heading"><span className="record-id">{d.source === 'extracted' ? `EXTRACTED${d.extraction_model ? ` · ${d.extraction_model}` : ''}` : d.source === 'review' ? 'REVIEWED' : 'MANUAL'} DECISION</span><h1>{d.text}</h1>{d.reason && <p>{d.reason}</p>}
      <div className="record-status-row"><StatusPill value={d.effective_status} derived={d.derived} />{d.derived && <span className="caption">Stored status: {d.status}</span>}{d.overdue && <StatusPill value="Overdue" />}</div>
      {manager && <div className="form-buttons"><button className="secondary" onClick={() => setEditing(true)}><Pencil size={15} />Edit</button><button className="secondary" onClick={() => setChanging(true)}><RefreshCw size={15} />Change status</button><button className="secondary danger-text" onClick={() => setDeleting(true)}><Trash2 size={15} />Delete</button></div>}</div>
    {d.derived && <div className="derived-note"><GitBranch size={17} /><div><strong>At Risk (derived)</strong>{d.derived_causes.map(cause => <p key={cause.upstream_decision_id}>Upstream decision <button className="text-action" onClick={() => openDecision(cause.upstream_decision_id)}>{cause.upstream_text}</button> is {cause.upstream_status}. This clears when the upstream decision recovers.</p>)}</div></div>}
    <dl className="definition-grid"><div><dt>Owner</dt><dd>{d.owner || 'Unassigned'}{d.owner_flag && d.owner_flag !== 'vague' ? ' (unconfirmed)' : ''}</dd></div><div><dt>Deadline</dt><dd>{d.deadline ? day(d.deadline) : d.deadline_unclear ? `Deadline not clear (“${d.deadline_text}”)` : 'None'}</dd></div><div><dt>Original meeting</dt><dd><button className="text-action" onClick={() => openMeetingAt(data.meeting.id, d.evidence_start)}>{data.meeting.title}</button></dd></div><div><dt>Last update</dt><dd>{d.last_update ? stamp(d.last_update) : '—'}</dd></div></dl>
    {data.replacement && <div className="derived-note"><ArrowRight size={17} /><p>Superseded by <button className="text-action" onClick={() => openDecision(data.replacement!.id)}>{data.replacement.text}</button></p></div>}
    {data.replaces.map(old => <div className="derived-note" key={old.id}><ArrowLeft size={17} /><p>Replaces <button className="text-action" onClick={() => openDecision(old.id)}>{old.text}</button></p></div>)}
    {data.review_items.length > 0 && <div className="derived-note review-note"><CircleAlert size={17} /><p>{data.review_items.length} open review {data.review_items.length === 1 ? 'item' : 'items'} for this decision. <button className="text-action" onClick={() => navigate('review')}>Open review queue</button></p></div>}
    <div className="screen-tabs" role="tablist" aria-label="Decision sections">{['Timeline', `Tasks (${data.tasks.length})`, 'Dependencies'].map(name => <button key={name} role="tab" aria-selected={tab === name.split(' ')[0]} className={tab === name.split(' ')[0] ? 'active' : ''} onClick={() => setTab(name.split(' ')[0])}>{name}</button>)}</div>
    {tab === 'Timeline' ? <div className="evidence-timeline">{data.history.map(row => <article key={row.id}><span className="timeline-dot" /><div className="history-heading"><span><strong>{historyTitle(row)}</strong><small>{stamp(row.created_at)}{row.actor_name ? ` · ${row.actor_name}` : row.change_type !== 'created' ? ' · automatic' : ''}{row.confidence !== null && row.confidence !== undefined ? ` · confidence ${row.confidence.toFixed(2)}` : ''}</small></span>{row.new_status && <StatusPill value={row.new_status} />}</div>
      {row.quote && <blockquote>“{row.quote}”</blockquote>}
      {row.meeting_id && <button className="history-source-link" onClick={() => openMeetingAt(row.meeting_id!, row.evidence_start)}>{row.meeting_title || 'Meeting'}<small>{row.evidence_start !== null ? `at ${clock(row.evidence_start)}` : 'open transcript'}<ArrowUpRight size={11} /></small></button>}
      {row.previous_deadline !== row.new_deadline && row.change_type !== 'created' && <div className="attribute-change"><span>Deadline</span><del>{row.previous_deadline || 'none'}</del><ArrowRight size={13} /><strong>{row.new_deadline || 'none'}</strong></div>}
      {row.previous_owner !== row.new_owner && row.change_type !== 'created' && <div className="attribute-change"><span>Owner</span><del>{row.previous_owner || 'Unassigned'}</del><ArrowRight size={13} /><strong>{row.new_owner || 'Unassigned'}</strong></div>}
      {row.reason && <p>{row.reason}</p>}</article>)}</div>
      : tab === 'Tasks' ? <div className="padded-panel">{data.tasks.length ? data.tasks.map(task => <button className="linked-item" key={task.id} onClick={() => openTask(task.id)}><ClipboardList size={18} /><span><strong>{task.title}</strong><small>{task.source} · {task.assignee}{task.due_date ? ` · due ${day(task.due_date)}` : ''}</small></span><StatusPill value={task.status} /></button>) : <p className="caption">No tasks linked. Add one from the Tasks page.</p>}<p className="caption">Task progress is separate: completing a task never completes the decision.</p></div>
      : <div className="padded-panel"><h3 className="small-heading">Depends on</h3>{data.upstream.length || data.dependency_targets.length ? <>{data.upstream.map(item => <button className="linked-item" key={item.id} onClick={() => openDecision(item.id)}><Network size={18} /><span><strong>{item.text}</strong><small>{item.source_type === 'extracted' ? 'Stated in a meeting' : 'Added manually'}</small></span><StatusPill value={item.status} /></button>)}{data.dependency_targets.map(item => <div className="linked-item" key={item.id}><Link2 size={18} /><span><strong>{item.target}</strong><small>Named dependency (not a decision)</small></span></div>)}</> : <p className="caption">No upstream dependencies.</p>}
        <h3 className="small-heading">Needed by</h3>{data.downstream.length ? data.downstream.map(item => <button className="linked-item" key={item.id} onClick={() => openDecision(item.id)}><Network size={18} /><span><strong>{item.text}</strong></span><StatusPill value={item.status} /></button>) : <p className="caption">No decision depends on this one.</p>}
        <button className="secondary" onClick={() => navigate('graph')}>Open dependency graph<ArrowUpRight size={15} /></button></div>}
    {editing && <EditDecision decision={d} projectId={null} close={() => setEditing(false)} saved={() => { setEditing(false); reload(); announce(); }} />}
    {changing && <ChangeStatus decision={d} close={() => setChanging(false)} saved={() => { setChanging(false); reload(); announce(); }} />}
    {deleting && <ConfirmDelete what="decision" detail="Its history, evidence links and dependencies are removed. Linked tasks are kept without a parent decision. The audit log keeps a snapshot." close={() => setDeleting(false)} confirm={async reason => { await api(`/api/decisions/${d.id}?reason=${encodeURIComponent(reason)}`, { method: 'DELETE' }); announce(); close(); }} />}
  </>;
}

function historyTitle(row: HistoryRow) {
  if (row.change_type === 'created') return 'Decision recorded';
  if (row.previous_status !== row.new_status) return `${row.previous_status} → ${row.new_status}`;
  return `Changed ${row.change_type.replaceAll('+', ' and ')}`;
}

function EditDecision({ decision, close, saved }: { decision: DecisionView; projectId: string | null; close: () => void; saved: () => void }) {
  const [projectId, setProjectId] = useState<string | null>(null);
  useEffect(() => { api<{ project_id: string }>(`/api/meetings/${decision.meeting_id}`).then(meeting => setProjectId(meeting.project_id)).catch(() => undefined); }, [decision.meeting_id]);
  const members = useMembers(projectId);
  const [text, setText] = useState(decision.text);
  const [owner, setOwner] = useState<Assignment>(assignmentOf(decision.owner_user_id, decision.owner));
  const [deadline, setDeadline] = useState(decision.deadline || '');
  const [reason, setReason] = useState(decision.reason || '');
  const [why, setWhy] = useState('');
  const [busy, setBusy] = useState(false); const [error, setError] = useState('');
  async function submit(event: React.FormEvent) {
    event.preventDefault(); setBusy(true); setError('');
    const chosen = assignmentPayload(owner);
    try {
      await api(`/api/decisions/${decision.id}`, jsonBody('PATCH', { text, owner: chosen.name, owner_user_id: chosen.user_id, deadline: deadline || null, reason: reason || null, change_reason: why || null }));
      saved();
    } catch (problem) { setError((problem as Error).message); setBusy(false); }
  }
  return <Dialog eyebrow="MANUAL CORRECTION" title="Edit decision" close={close}><form className="preview-form" onSubmit={submit}>
    <label>Decision text<textarea rows={3} required maxLength={500} value={text} onChange={event => setText(event.target.value)} /></label>
    <AssigneeField label="Owner" members={members} value={owner} onChange={setOwner} />
    <label>Deadline<input type="date" className="text-input" value={deadline} onChange={event => setDeadline(event.target.value)} /></label>
    <label>Reason for the decision<textarea rows={2} maxLength={1000} value={reason} onChange={event => setReason(event.target.value)} /></label>
    <label>Why are you changing it?<textarea rows={2} maxLength={500} placeholder="Kept in the decision history" value={why} onChange={event => setWhy(event.target.value)} /></label>
    {error && <p className="error-banner" role="alert">{error}</p>}
    <div className="dialog-actions"><button type="button" className="secondary" onClick={close}>Cancel</button><button className="primary" disabled={busy}>{busy ? <LoaderCircle className="spin" size={16} /> : <Check size={16} />}Save changes</button></div>
  </form></Dialog>;
}

function ChangeStatus({ decision, close, saved }: { decision: DecisionView; close: () => void; saved: () => void }) {
  const [status, setStatus] = useState(decision.status === 'Active' ? 'At Risk' : 'Active');
  const [why, setWhy] = useState('');
  const [replacement, setReplacement] = useState('');
  const [projectDecisions, setProjectDecisions] = useState<DecisionView[]>([]);
  const [busy, setBusy] = useState(false); const [error, setError] = useState('');
  useEffect(() => {
    if (status !== 'Superseded' || projectDecisions.length) return;
    api<{ project_id: string }>(`/api/meetings/${decision.meeting_id}`).then(meeting => api<DecisionView[]>(`/api/projects/${meeting.project_id}/decisions`)).then(setProjectDecisions).catch(() => undefined);
  }, [status]);
  async function submit(event: React.FormEvent) {
    event.preventDefault(); setBusy(true); setError('');
    try { await api(`/api/decisions/${decision.id}`, jsonBody('PATCH', { status, change_reason: why, replacement_id: status === 'Superseded' ? replacement || null : undefined })); saved(); }
    catch (problem) { setError((problem as Error).message); setBusy(false); }
  }
  return <Dialog eyebrow="MANUAL STATUS CHANGE" title="Change decision status" close={close}><form className="preview-form" onSubmit={submit}>
    <p className="form-explanation">Current status: <StatusPill value={decision.status} />. {FINAL.includes(decision.status) ? 'This decision is final; reopening it needs a reason.' : 'Manual changes are recorded with your name and reason.'}</p>
    <label>New status<select value={status} onChange={event => setStatus(event.target.value)}>{DECISION_STATUSES.filter(item => item !== decision.status).map(item => <option key={item}>{item}</option>)}</select></label>
    {status === 'Superseded' && <label>Replaced by<select required value={replacement} onChange={event => setReplacement(event.target.value)}><option value="">Choose the replacing decision</option>{projectDecisions.filter(item => item.id !== decision.id).map(item => <option key={item.id} value={item.id}>{item.text}</option>)}</select></label>}
    <label>Reason<textarea rows={3} required maxLength={500} value={why} onChange={event => setWhy(event.target.value)} placeholder="Why is the status changing?" /></label>
    {error && <p className="error-banner" role="alert">{error}</p>}
    <div className="dialog-actions"><button type="button" className="secondary" onClick={close}>Cancel</button><button className="primary" disabled={busy || !why.trim()}>{busy ? <LoaderCircle className="spin" size={16} /> : <Check size={16} />}Change status</button></div>
  </form></Dialog>;
}

function ConfirmDelete({ what, detail, close, confirm }: { what: string; detail: string; close: () => void; confirm: (reason: string) => Promise<void> }) {
  const [reason, setReason] = useState(''); const [busy, setBusy] = useState(false); const [error, setError] = useState('');
  return <Dialog eyebrow="DELETE" title={`Delete this ${what}?`} close={close}><div className="preview-form"><p className="form-explanation">{detail}</p>
    <label>Reason <small>optional</small><input className="text-input" maxLength={500} value={reason} onChange={event => setReason(event.target.value)} /></label>
    {error && <p className="error-banner" role="alert">{error}</p>}
    <div className="dialog-actions"><button className="secondary" onClick={close}>Cancel</button><button className="danger-button" disabled={busy} onClick={async () => { setBusy(true); try { await confirm(reason); } catch (problem) { setError((problem as Error).message); setBusy(false); } }}><Trash2 size={16} />Delete {what}</button></div></div></Dialog>;
}

// ----- Tasks (UC-13) -----------------------------------------------------------------

type MeetingOption = { id: string; title: string; created_at: string; meeting_date?: string | null };

export function LiveTasks({ projectId, user, isManager, meetings }: { projectId: string | null; user: User; isManager: boolean; meetings: MeetingOption[] }) {
  const { openTask } = useWorkspace();
  const { data, error, reload } = useLoad<TaskView[]>(projectId ? `/api/projects/${projectId}/tasks` : null);
  useTrackingChanged(reload);
  const [view, setView] = useViewState('tasks.view', 'List');
  const [filter, setFilter] = useViewState('tasks.filter', 'all');
  const [query, setQuery] = useViewState('tasks.query', '');
  const [mine, setMine] = useViewState('tasks.mine', false);
  const [creating, setCreating] = useState(false);
  if (!projectId) return <Empty title="Create or join a project" description="Tasks belong to a project." />;
  const today = new Date().toISOString().slice(0, 10);
  const visible = (data || []).filter(task => (filter === 'all' || task.status === filter) && (!mine || task.assignee_user_id === user.id) && `${task.title} ${task.assignee} ${task.decision_text || ''}`.toLowerCase().includes(query.toLowerCase()));
  const late = (task: TaskView) => Boolean(task.due_date && task.due_date < today && !['Completed', 'Cancelled'].includes(task.status));
  return <>
    <Heading eyebrow="ACCOUNTABLE FOLLOW-THROUGH" title="Tasks" description="Work that follows from decisions. Tasks can stand alone or link to several meetings." help="Any project member can create a task. Project Managers edit any task; Team Members edit tasks assigned to them. Task status never changes a decision's status."><button className="primary" onClick={() => setCreating(true)}><Plus size={17} />Add task</button></Heading>
    <section className="panel"><div className="panel-heading"><h2>Project tasks <span className="muted-count">{data?.length ?? ''}</span></h2><div className="segmented" aria-label="Task view">{['List', 'Board'].map(name => <button key={name} aria-pressed={view === name} className={view === name ? 'active' : ''} onClick={() => setView(name)}>{name}</button>)}</div></div>
      <div className="product-filters"><label className="search"><Search size={16} /><input aria-label="Search tasks" placeholder="Search tasks, assignees, decisions…" value={query} onChange={event => setQuery(event.target.value)} /></label><select aria-label="Filter task status" value={filter} onChange={event => setFilter(event.target.value)}><option value="all">All task statuses</option>{TASK_STATUSES.map(status => <option key={status}>{status}</option>)}</select><label className="checkbox-label"><input type="checkbox" checked={mine} onChange={event => setMine(event.target.checked)} />Assigned to me</label></div>
      {error && <p className="error-banner" role="alert">{error}</p>}
      {!data ? <div className="loading"><LoaderCircle className="spin" />Loading tasks…</div> : !visible.length ? <Empty title={data.length ? 'No matching tasks' : 'No tasks yet'} description={data.length ? 'Try another search or status.' : 'Add a task, or process a meeting to extract tasks from it.'} icon={<ClipboardList size={26} />} />
        : view === 'Board' ? <div className="task-board">{TASK_STATUSES.map(status => <div key={status}><h3>{status}<span>{visible.filter(task => task.status === status).length}</span></h3>{visible.filter(task => task.status === status).map(task => <button className="task-tile" onClick={() => openTask(task.id)} key={task.id}><span className="record-id">{task.source.toUpperCase()}</span><strong>{task.title}</strong><small>{task.assignee}{task.due_date ? ` · ${day(task.due_date)}` : ''}</small>{late(task) && <span className="overdue-text">Past due</span>}{task.decision_text && <span className="caption">{task.decision_text}</span>}</button>)}</div>)}</div>
        : <div className="task-list">{visible.map(task => <button className="task-row" onClick={() => openTask(task.id)} key={task.id}><span className="task-check">{task.status === 'Completed' ? <Check size={15} /> : <ClipboardList size={17} />}</span><span className="task-title"><strong>{task.title}</strong><small>{task.source} · {task.decision_text ? `Decision: ${task.decision_text}` : 'No parent decision'} · {task.meeting_ids.length ? `${task.meeting_ids.length} meeting${task.meeting_ids.length === 1 ? '' : 's'}` : 'Standalone'}</small></span><span className="person-chip">{task.assignee}{task.assignee_user_id === user.id ? ' (you)' : ''}</span><span className={`task-due ${late(task) ? 'overdue-date' : ''}`}>{task.due_date ? day(task.due_date) : '—'}</span><StatusPill value={task.status} />{task.needs_reassignment ? <ReassignmentFlag /> : null}<ChevronRight size={15} /></button>)}</div>}
    </section>
    <div className="rule-note"><Link2 size={17} /><p><strong>Task progress and decision status are separate.</strong> Finishing a task does not complete its parent decision.</p></div>
    {creating && <TaskEditor projectId={projectId} meetings={meetings} isManager={isManager} close={() => setCreating(false)} saved={task => { setCreating(false); reload(); openTask(task.id); }} />}
  </>;
}

function TaskEditor({ projectId, task, meetings, close, saved }: { projectId: string; task?: TaskView; meetings: MeetingOption[]; isManager: boolean; close: () => void; saved: (task: TaskView) => void }) {
  const members = useMembers(projectId);
  const decisions = useLoad<DecisionView[]>(`/api/projects/${projectId}/decisions`).data || [];
  const [title, setTitle] = useState(task?.title || '');
  const [description, setDescription] = useState(task?.description || '');
  const [assignee, setAssignee] = useState<Assignment>(assignmentOf(task?.assignee_user_id || null, task?.assignee || null));
  const [due, setDue] = useState(task?.due_date || '');
  const [status, setStatus] = useState<string>(task?.status || 'To Do');
  const [decisionId, setDecisionId] = useState(task?.decision_id || '');
  const [meetingIds, setMeetingIds] = useState<string[]>(task?.meeting_ids || []);
  const [why, setWhy] = useState('');
  const [busy, setBusy] = useState(false); const [error, setError] = useState('');
  async function submit(event: React.FormEvent) {
    event.preventDefault(); setBusy(true); setError('');
    const chosen = assignmentPayload(assignee);
    const body = { title, description, assignee: chosen.name, assignee_user_id: chosen.user_id, due_date: due || null, status, decision_id: decisionId || null };
    try {
      if (task) saved(await api<TaskView>(`/api/tasks/${task.id}`, jsonBody('PATCH', { ...body, change_reason: why || null })));
      else saved(await api<TaskView>(`/api/projects/${projectId}/tasks`, jsonBody('POST', { ...body, meeting_ids: meetingIds })));
    } catch (problem) { setError((problem as Error).message); setBusy(false); }
  }
  return <Dialog eyebrow={task ? 'EDIT TASK' : 'NEW TASK'} title={task ? 'Edit task' : 'Add a task'} close={close} wide><form className="preview-form" onSubmit={submit}>
    <label>Title<input className="text-input" required maxLength={200} value={title} onChange={event => setTitle(event.target.value)} /></label>
    <label>Description<textarea rows={3} maxLength={2000} value={description} onChange={event => setDescription(event.target.value)} /></label>
    <div className="form-two"><AssigneeField label="Assignee" members={members} value={assignee} onChange={setAssignee} /><label>Due date<input type="date" className="text-input" value={due} onChange={event => setDue(event.target.value)} /></label></div>
    <div className="form-two"><label>Status<select value={status} onChange={event => setStatus(event.target.value)}>{TASK_STATUSES.map(item => <option key={item}>{item}</option>)}</select></label>
      <label>Parent decision <small>optional</small><select value={decisionId} onChange={event => setDecisionId(event.target.value)}><option value="">No parent decision</option>{decisions.map(item => <option key={item.id} value={item.id}>{item.text.slice(0, 90)}</option>)}</select></label></div>
    {!task && <fieldset className="meeting-picker"><legend>Related meetings <small>optional · leave empty for a standalone task</small></legend>{meetings.length ? meetings.map(meeting => <label key={meeting.id} className="checkbox-label"><input type="checkbox" checked={meetingIds.includes(meeting.id)} onChange={event => setMeetingIds(event.target.checked ? [...meetingIds, meeting.id] : meetingIds.filter(id => id !== meeting.id))} />{meeting.title} <small>{day(meeting.meeting_date || meeting.created_at)}</small></label>) : <p className="caption">No meetings in this project yet.</p>}</fieldset>}
    {task && <label>Reason for the change <small>optional</small><input className="text-input" maxLength={500} value={why} onChange={event => setWhy(event.target.value)} /></label>}
    {error && <p className="error-banner" role="alert">{error}</p>}
    <div className="dialog-actions"><button type="button" className="secondary" onClick={close}>Cancel</button><button className="primary" disabled={busy}>{busy ? <LoaderCircle className="spin" size={16} /> : <Check size={16} />}{task ? 'Save changes' : 'Create task'}</button></div>
  </form></Dialog>;
}

type TaskDetailData = { task: TaskView; meetings: { id: string; title: string; meeting_date: string }[]; decision: DecisionView | null; history: { id: string; action: string; actor_name: string | null; reason: string | null; created_at: string; previous: Record<string, unknown> | null; new: Record<string, unknown> | null }[]; evidence: Evidence[]; viewer_role: 'manager' | 'member' };

export function TaskRecord({ id, user, meetings, close }: { id: string; user: User; meetings: MeetingOption[]; close: () => void }) {
  const { openDecision, openMeetingAt } = useWorkspace();
  const { data, error, reload } = useLoad<TaskDetailData>(`/api/tasks/${id}`, [id]);
  const [editing, setEditing] = useState(false); const [deleting, setDeleting] = useState(false);
  const [linking, setLinking] = useState(''); const [problem, setProblem] = useState('');
  if (error) return <div className="padded-panel"><p className="error-banner" role="alert">{error}</p><button className="secondary" onClick={close}>Close</button></div>;
  if (!data) return <div className="loading"><LoaderCircle className="spin" />Loading task…</div>;
  const task = data.task; const manager = data.viewer_role === 'manager';
  const canEdit = manager || task.assignee_user_id === user.id;
  async function link(meetingId: string, remove = false) {
    setProblem('');
    try { await api(`/api/tasks/${task.id}/meetings/${meetingId}`, { method: remove ? 'DELETE' : 'POST' }); setLinking(''); reload(); announce(); }
    catch (failure) { setProblem((failure as Error).message); }
  }
  return <>
    <div className="drawer-record-heading"><span className="record-id">{task.source.toUpperCase()} TASK</span><h1>{task.title}</h1>{task.description && <p>{task.description}</p>}<div className="record-status-row"><StatusPill value={task.status} />{task.needs_reassignment ? <ReassignmentFlag /> : null}</div>
      {canEdit && <div className="form-buttons"><button className="secondary" onClick={() => setEditing(true)}><Pencil size={15} />Edit task</button>{manager && <button className="secondary danger-text" onClick={() => setDeleting(true)}><Trash2 size={15} />Delete</button>}</div>}</div>
    <dl className="definition-grid"><div><dt>Assignee</dt><dd>{task.assignee}</dd></div><div><dt>Due date</dt><dd>{task.due_date ? day(task.due_date) : 'None'}</dd></div><div><dt>Created</dt><dd>{stamp(task.created_at)}</dd></div><div><dt>Creation source</dt><dd>{task.source}</dd></div></dl>
    <section className="drawer-section"><h2>Parent decision</h2>{data.decision ? <button className="connected-record" onClick={() => openDecision(data.decision!.id)}><GitBranch size={18} /><span><strong>{data.decision.text}</strong><small>{data.decision.status}</small></span><ArrowRight size={16} /></button> : <p className="caption">No parent decision.</p>}</section>
    <section className="drawer-section"><h2>Meetings</h2>{data.meetings.length ? data.meetings.map(meeting => <div className="connected-record" key={meeting.id}><FileText size={18} /><button className="text-action" onClick={() => openMeetingAt(meeting.id, null)}><strong>{meeting.title}</strong> <small>{day(meeting.meeting_date)}</small></button>{canEdit && <button className="icon-button" aria-label={`Unlink ${meeting.title}`} onClick={() => void link(meeting.id, true)}><X size={15} /></button>}</div>) : <p className="caption">Standalone task: not linked to a meeting.</p>}
      {canEdit && <div className="inline-link"><select aria-label="Link a meeting" value={linking} onChange={event => setLinking(event.target.value)}><option value="">Link another meeting…</option>{meetings.filter(meeting => !task.meeting_ids.includes(meeting.id)).map(meeting => <option key={meeting.id} value={meeting.id}>{meeting.title}</option>)}</select><button className="secondary compact" disabled={!linking} onClick={() => void link(linking)}><Link2 size={14} />Link</button></div>}
      {problem && <p className="error-banner" role="alert">{problem}</p>}</section>
    {data.evidence.length > 0 && <section className="drawer-section"><h2>Mentioned in meetings</h2>{data.evidence.map(item => <div key={item.id}><blockquote>“{item.quote}”</blockquote><button className="history-source-link" onClick={() => openMeetingAt(item.meeting_id, item.start_seconds)}>{item.meeting_title}<small>at {clock(item.start_seconds)}<ArrowUpRight size={11} /></small></button></div>)}</section>}
    <section className="drawer-section"><h2>History</h2>{data.history.map(row => <div className="audit-row" key={row.id}><span /><div><strong>{row.action.replaceAll('_', ' ')}</strong>{row.new && <p>{Object.entries(row.new).filter(([key]) => !['id', 'project_id', 'updated_at', 'created_at'].includes(key)).map(([key, value]) => `${key.replaceAll('_', ' ')}: ${row.previous && key in row.previous ? `${row.previous[key] ?? '—'} → ` : ''}${value ?? '—'}`).join(' · ')}</p>}{row.reason && <p>Reason: {row.reason}</p>}<small>{stamp(row.created_at)}{row.actor_name ? ` · ${row.actor_name}` : ''}</small></div></div>)}</section>
    {editing && <TaskEditor projectId={task.project_id} task={task} meetings={meetings} isManager={manager} close={() => setEditing(false)} saved={() => { setEditing(false); reload(); announce(); }} />}
    {deleting && <ConfirmDelete what="task" detail="The task is archived and hidden. Its history is kept in the audit log." close={() => setDeleting(false)} confirm={async () => { await api(`/api/tasks/${task.id}`, { method: 'DELETE' }); announce(); close(); }} />}
  </>;
}

// ----- Alerts (UC-10) ----------------------------------------------------------------

export function LiveAlerts({ projectId }: { projectId: string | null }) {
  const { openDecision, openTask, openMeetingAt } = useWorkspace();
  const { data, error, reload } = useLoad<Alert[]>(projectId ? `/api/projects/${projectId}/alerts` : null);
  useTrackingChanged(reload);
  const [filter, setFilter] = useViewState('alerts.filter', 'All');
  const [unreadOnly, setUnreadOnly] = useViewState('alerts.unread', false);
  async function read(alert: Alert) { if (!alert.read_at) { await api(`/api/alerts/${alert.id}/read`, { method: 'POST' }).catch(() => undefined); reload(); window.dispatchEvent(new Event('alerts-changed')); } }
  async function readAll() { await api(`/api/projects/${projectId}/alerts/read-all`, { method: 'POST' }); reload(); window.dispatchEvent(new Event('alerts-changed')); }
  if (!projectId) return <Empty title="Create or join a project" description="Alerts belong to a project." />;
  const kinds = ['All', 'Blocked', 'At Risk', 'Delayed', 'Overdue', 'Task assigned', 'Derived'];
  const visible = (data || []).filter(alert => (filter === 'All' || (filter === 'Derived' ? alert.derived : alert.alert_type === filter)) && (!unreadOnly || !alert.read_at));
  return <>
    <Heading eyebrow="EARLY SIGNALS" title="Alerts" description="Blocked work, postponements, dependency risks, missed deadlines and new assignments." help="You receive alerts for decisions you own and, as a Project Manager, for the whole project. The same alert is not repeated within 24 hours."><button className="secondary" onClick={() => void readAll()} disabled={!data?.some(alert => !alert.read_at)}><CheckCheck size={16} />Mark all read</button></Heading>
    <section className="panel"><div className="screen-tabs" role="tablist" aria-label="Alert filters">{kinds.map(kind => <button key={kind} role="tab" aria-selected={filter === kind} className={filter === kind ? 'active' : ''} onClick={() => setFilter(kind)}>{kind}</button>)}<label className="checkbox-label tab-check"><input type="checkbox" checked={unreadOnly} onChange={event => setUnreadOnly(event.target.checked)} />Unread only</label></div>
      {error && <p className="error-banner" role="alert">{error}</p>}
      {!data ? <div className="loading"><LoaderCircle className="spin" />Loading alerts…</div> : visible.length ? <div className="alert-list">{visible.map(alert => <article key={alert.id} className={alert.read_at ? 'read' : 'unread'}><span className={`alert-icon alert-${alert.alert_type.toLowerCase().replaceAll(' ', '-')}`}><CircleAlert size={21} /></span><div>
        <div className="alert-title"><h3>{alert.decision_text || alert.task_title || alert.alert_type}</h3><StatusPill value={alert.alert_type} derived={Boolean(alert.derived)} />{!alert.read_at && <span className="unread-dot" aria-label="Unread" />}</div>
        <p>{readable(alert.reason)}</p>{alert.evidence_quote && <blockquote>“{alert.evidence_quote}”</blockquote>}
        <div className="evidence-meta"><span>{stamp(alert.updated_at)}</span><span>{alert.severity} severity</span>{alert.derived ? <span>Derived from a dependency</span> : null}</div>
        <div className="form-buttons">{alert.decision_id && <button className="text-action" onClick={() => { void read(alert); openDecision(alert.decision_id!); }}>Open decision<ArrowRight size={14} /></button>}{alert.task_id && <button className="text-action" onClick={() => { void read(alert); openTask(alert.task_id!); }}>Open task<ArrowRight size={14} /></button>}{alert.evidence_meeting_id && <button className="text-action" onClick={() => { void read(alert); openMeetingAt(alert.evidence_meeting_id!, alert.evidence_start); }}>Jump to evidence<ArrowUpRight size={14} /></button>}{!alert.read_at && <button className="text-action" onClick={() => void read(alert)}>Mark read</button>}</div>
      </div></article>)}</div> : <Empty title={data.length ? 'No alerts match' : 'No alerts'} description="Alerts appear when a decision becomes At Risk, Blocked or Delayed, misses its deadline, or a task is assigned to you." icon={<Bell size={26} />} />}
    </section>
  </>;
}

export function AlertBell({ projectId, onOpen }: { projectId: string | null; onOpen: () => void }) {
  const [count, setCount] = useState(0);
  useEffect(() => {
    if (!projectId) { setCount(0); return; }
    let alive = true;
    const load = () => { if (!document.hidden) background<{ unread: number }>(`/api/alerts/unread?project_id=${projectId}`).then(result => { if (alive) setCount(result.unread); }).catch(() => undefined); };
    load(); const timer = setInterval(load, 30000);
    window.addEventListener('alerts-changed', load); window.addEventListener('tracking-changed', load);
    return () => { alive = false; clearInterval(timer); window.removeEventListener('alerts-changed', load); window.removeEventListener('tracking-changed', load); };
  }, [projectId]);
  return <button className="icon-button alert-bell" aria-label={count ? `${count} unread alerts` : 'Alerts'} onClick={onOpen}><Bell size={18} />{count > 0 && <span className="bell-count">{count > 99 ? '99+' : count}</span>}</button>;
}

// ----- Review queue (UC-08) ----------------------------------------------------------

type ReviewDetail = { item: ReviewItem; context: { segment_id: number; text: string; start: number | null; speaker: string | null }[]; decision: DecisionView | null; viewer_role: 'manager' | 'member'; members: Member[] };

export function LiveReview({ projectId, isManager }: { projectId: string | null; isManager: boolean }) {
  const [state, setState] = useViewState('review.state', 'open');
  const [type, setType] = useViewState('review.type', 'all');
  const { data, error, reload } = useLoad<ReviewItem[]>(projectId ? `/api/projects/${projectId}/review?status=${state}` : null);
  useTrackingChanged(reload);
  const [selected, setSelected] = useState<string | null>(null);
  const visible = (data || []).filter(item => type === 'all' || item.review_type === type);
  useEffect(() => { if (visible.length && !visible.some(item => item.id === selected)) setSelected(visible[0].id); }, [data, type]);
  if (!projectId) return <Empty title="Create or join a project" description="The review queue belongs to a project." />;
  return <>
    <Heading eyebrow="HUMAN CONFIRMATION" title="Review queue" description="Uncertain links, unclear owners, disallowed transitions and conflicts wait here before they change a record." help="Automatic updates below the confidence threshold, keyword-rule matches, transitions outside the lifecycle and updates that conflict with a later manual change are never applied automatically. Only Project Managers resolve items; the first resolution wins." />
    <section className="panel"><div className="product-filters"><select aria-label="Review state" value={state} onChange={event => setState(event.target.value)}><option value="open">Open</option><option value="accepted">Accepted</option><option value="rejected">Rejected</option><option value="all">All</option></select><select aria-label="Review type" value={type} onChange={event => setType(event.target.value)}><option value="all">All types</option>{Object.entries(reviewLabels).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select><span className="caption">{visible.length} items</span></div>
      {error && <p className="error-banner" role="alert">{error}</p>}
      {!data ? <div className="loading"><LoaderCircle className="spin" />Loading…</div> : !visible.length ? <Empty title="Nothing to review" description="Suggestions that need a person's confirmation will appear here." icon={<ShieldCheck size={26} />} /> : <div className="review-layout">
        <div className="review-items">{visible.map(item => <button className={selected === item.id ? 'active' : ''} onClick={() => setSelected(item.id)} key={item.id}><span className="eyebrow">{reviewLabels[item.review_type] || item.review_type}{item.outdated ? ' · OUTDATED' : ''}</span><strong>{item.decision_text || item.task_title || item.meeting_title}</strong><small>{item.meeting_title} · {stamp(item.created_at)}</small><ChevronRight size={15} /></button>)}</div>
        {selected && <ReviewPanel key={selected} id={selected} isManager={isManager} done={() => { reload(); announce(); }} />}
      </div>}
    </section>
  </>;
}

function ReviewPanel({ id, isManager, done }: { id: string; isManager: boolean; done: () => void }) {
  const { openDecision, openMeetingAt } = useWorkspace();
  const { data, error } = useLoad<ReviewDetail>(`/api/review/${id}`, [id]);
  const [note, setNote] = useState(''); const [status, setStatus] = useState(''); const [deadline, setDeadline] = useState('');
  const [owner, setOwner] = useState<Assignment>({ userId: null, name: '' }); const [taskStatus, setTaskStatus] = useState(''); const [text, setText] = useState('');
  const [busy, setBusy] = useState(false); const [problem, setProblem] = useState('');
  useEffect(() => {
    if (!data) return;
    setStatus(data.item.suggested_status || '');
    setDeadline(String(data.item.suggestion?.new_deadline || ''));
    setTaskStatus(String(data.item.suggestion?.task_status || 'Completed'));
    setText(String(data.item.suggestion?.text || ''));
    const suggested = String(data.item.suggestion?.owner || '');
    const member = data.members.find(m => m.name.toLowerCase() === suggested.toLowerCase());
    setOwner(member ? { userId: member.user_id, name: member.name } : { userId: null, name: suggested });
  }, [data]);
  if (error) return <article className="review-detail"><p className="error-banner">{error}</p></article>;
  if (!data) return <article className="review-detail"><div className="loading"><LoaderCircle className="spin" />Loading…</div></article>;
  const item = data.item; const open = item.status === 'open';
  const statusType = ['low_confidence_link', 'disallowed_transition', 'manual_conflict'].includes(item.review_type);
  async function resolve(action: 'accept' | 'reject') {
    setBusy(true); setProblem('');
    const chosen = assignmentPayload(owner);
    const body: Record<string, unknown> = { action, note: note || null };
    if (action === 'accept' && statusType) { body.status = status || null; body.new_deadline = deadline || null; }
    if (action === 'accept' && item.review_type === 'uncertain_owner') { body.owner = chosen.name; body.owner_user_id = chosen.user_id; }
    if (action === 'accept' && item.review_type === 'task_update') body.task_status = taskStatus;
    if (action === 'accept' && item.review_type === 'possible_decision') { body.text = text.trim(); body.owner = chosen.name; body.owner_user_id = chosen.user_id; body.new_deadline = deadline || null; }
    try { await api(`/api/review/${item.id}/resolve`, jsonBody('POST', body)); done(); }
    catch (failure) { setProblem((failure as Error).message); setBusy(false); }
  }
  return <article className="review-detail">
    <span className="subtle-chip">{reviewLabels[item.review_type] || item.review_type}{item.confidence !== null ? ` · confidence ${item.confidence.toFixed(2)}` : item.review_type === 'low_confidence_link' ? ' · keyword rule, no confidence' : ''}</span>
    <h2>{item.decision_text || item.task_title || `Meeting: ${item.meeting_title}`}</h2>
    <p>{item.reason}</p>
    {item.outdated && <p className="speaker-warning" role="alert">This decision changed after the suggestion was made. Check the current record before accepting.</p>}
    {data.context.length > 0 && <div className="review-context">{data.context.map(line => <p key={line.segment_id} className={line.segment_id === item.segment_id ? 'focus-line' : ''}><span className="timestamp">{clock(line.start)}</span><span>{line.speaker && !line.text.startsWith(`${line.speaker}:`) && <strong>{line.speaker}: </strong>}{line.text}</span></p>)}{item.meeting_id && <button className="text-action review-open-transcript" onClick={() => openMeetingAt(item.meeting_id!, item.statement_start)}>Open {item.meeting_title} transcript<ArrowUpRight size={13} /></button>}</div>}
    {statusType && <div className="review-comparison"><div><span>Current</span><strong>{data.decision?.status || item.current_status}</strong></div><ArrowRight size={18} /><div><span>Suggested</span><strong>{item.suggested_status}</strong>{item.suggestion?.update_type ? <small>{String(item.suggestion.update_type)}</small> : null}</div></div>}
    {item.suggestion?.explanation ? <p className="caption">Verifier: {String(item.suggestion.explanation)}</p> : null}
    {item.decision_id && <button className="text-action" onClick={() => openDecision(item.decision_id!)}>Open decision record<ArrowUpRight size={13} /></button>}
    {!open ? <p className="caption">{item.status === 'accepted' ? 'Accepted' : 'Rejected'} by {item.resolved_by_name} · {item.resolved_at ? stamp(item.resolved_at) : ''}{item.resolution_note ? ` · ${item.resolution_note}` : ''}</p>
      : !isManager ? <p className="caption">A Project Manager resolves review items.</p>
      : <div className="preview-form">
        {statusType && <div className="form-two"><label>Status to apply<select value={status} onChange={event => setStatus(event.target.value)}>{DECISION_STATUSES.map(value => <option key={value}>{value}</option>)}</select></label><label>New deadline <small>optional</small><input type="date" className="text-input" value={deadline} onChange={event => setDeadline(event.target.value)} /></label></div>}
        {item.review_type === 'uncertain_owner' && <AssigneeField label="Owner" members={data.members} value={owner} onChange={setOwner} />}
        {item.review_type === 'possible_decision' && <><label>Decision <small>write what was decided</small><textarea rows={3} maxLength={500} value={text} onChange={event => setText(event.target.value)} /></label><div className="form-two"><AssigneeField label="Owner" members={data.members} value={owner} onChange={setOwner} /><label>Deadline <small>optional</small><input type="date" className="text-input" value={deadline} onChange={event => setDeadline(event.target.value)} /></label></div></>}
        {item.review_type === 'task_update' && <label>Task status<select value={taskStatus} onChange={event => setTaskStatus(event.target.value)}>{TASK_STATUSES.map(value => <option key={value}>{value}</option>)}</select></label>}
        <label>Note <small>optional</small><textarea rows={2} maxLength={1000} value={note} onChange={event => setNote(event.target.value)} /></label>
        {problem && <p className="error-banner" role="alert">{problem}</p>}
        <div className="form-buttons"><button className="primary" disabled={busy} onClick={() => void resolve('accept')}><Check size={16} />{item.review_type === 'invalid_model_output' ? 'Retry extraction' : 'Accept'}</button><button className="secondary" disabled={busy} onClick={() => void resolve('reject')}><X size={16} />Reject</button></div>
      </div>}
  </article>;
}

// ----- Settings (UC-14, UC-15) -------------------------------------------------------

type DetectorScore = { precision: number | null; recall: number | null; gold_decisions: number };
type AdminSettings = { settings: Record<string, string | number | boolean | null>; installed: { whisper: string[]; ollama: string[]; ollama_available: boolean }; detector?: { installed: boolean; folder: string | null; threshold?: number; base_model?: string; test?: Record<string, DetectorScore> }; device: string; compute_type: string; device_note: string };
type Backup = { name: string; size_bytes: number; status: string; created_at?: string; kind?: string; counts?: Record<string, number>; error?: string; modified_at: string };

export function LiveSettings({ user, projectName, model, workerOnline }: { user: User & { is_admin?: boolean }; projectName?: string; model?: string; workerOnline: boolean }) {
  const [tab, setTab] = useState('Workspace');
  const tabs = ['Workspace', 'Local processing', ...(user.is_admin ? ['Users', 'Backups', 'System audit'] : []), 'Privacy & access'];
  return <>
    <Heading eyebrow="YOUR WORKSPACE" title="Settings" description={user.is_admin ? 'You are a system administrator: you can change models and thresholds, manage administrators and run backups.' : 'How this workspace processes and stores meeting information. Only administrators change system settings.'} />
    <section className="panel"><div className="screen-tabs" role="tablist" aria-label="Settings sections">{tabs.map(name => <button role="tab" aria-selected={tab === name} className={tab === name ? 'active' : ''} key={name} onClick={() => setTab(name)}>{name}</button>)}</div>
      <div className="settings-content">{tab === 'Workspace' ? <><h2>Account & workspace</h2><dl className="settings-rows"><div><dt>Name</dt><dd>{user.name}</dd></div><div><dt>Email</dt><dd>{user.email}</dd></div><div><dt>Current project</dt><dd>{projectName || 'No project'}</dd></div><div><dt>System role</dt><dd>{user.is_admin ? 'Administrator' : 'User'}</dd></div></dl></>
        : tab === 'Local processing' ? <ModelSettings admin={Boolean(user.is_admin)} model={model} workerOnline={workerOnline} />
        : tab === 'Users' ? <UsersAdmin self={user.id} />
        : tab === 'Backups' ? <BackupsAdmin />
        : tab === 'System audit' ? <SystemAudit />
        : <><h2>Account protection & storage</h2><dl className="settings-rows"><div><dt>Meeting access</dt><dd>Project members only · Project Manager / Team Member roles</dd></div><div><dt>Session</dt><dd>Ends after 30 minutes without activity, or at sign-out</dd></div><div><dt>Failed sign-ins</dt><dd>Account locked for 15 minutes after 5 failures</dd></div><div><dt>Password storage</dt><dd>Salted PBKDF2 hashes</dd></div><div><dt>Storage encryption</dt><dd>Not implemented · Use OS disk encryption</dd></div><div><dt>Network access</dt><dd>This computer only (loopback)</dd></div></dl><div className="rule-note"><Database size={18} /><p>Protect the data folder and backups. Meeting files must never be committed to Git.</p></div></>}</div></section>
  </>;
}

function ModelSettings({ admin, model, workerOnline }: { admin: boolean; model?: string; workerOnline: boolean }) {
  const { data, error, reload, setData } = useLoad<AdminSettings>(admin ? '/api/admin/settings' : null);
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false); const [problem, setProblem] = useState(''); const [notice, setNotice] = useState('');
  useEffect(() => { if (data) setDraft(Object.fromEntries(Object.entries(data.settings).map(([key, value]) => [key, String(value ?? '')]))); }, [data]);
  if (!admin) return <><h2>Meeting content stays local</h2><p>Speech recognition and decision extraction run on this computer with explicitly downloaded models.</p><dl className="settings-rows"><div><dt>Transcription model</dt><dd>{model || 'Loading…'}</dd></div><div><dt>Processing service</dt><dd>{workerOnline ? 'Ready' : 'Unavailable'}</dd></div><div><dt>Recording limit</dt><dd>500 MB</dd></div></dl><p className="inline-explanation">Ask an administrator to change models or thresholds. There is no hosted inference fallback.</p></>;
  async function save(event: React.FormEvent) {
    event.preventDefault(); if (!data) return;
    setBusy(true); setProblem(''); setNotice('');
    const changes: Record<string, unknown> = {};
    for (const [key, value] of Object.entries(draft)) {
      if (String(data.settings[key] ?? '') === value) continue;
      if (key === 'detector_threshold' && value === '') continue;
      changes[key] = key.endsWith('threshold') ? Number(value) : (key === 'verify_extraction' || key === 'use_detector') ? value === 'true' : value;
    }
    if (!Object.keys(changes).length) { setBusy(false); setNotice('Nothing changed.'); return; }
    try { setData(await api<AdminSettings>('/api/admin/settings', jsonBody('PUT', changes))); setNotice('Settings saved. New jobs use them.'); }
    catch (failure) { setProblem((failure as Error).message); }
    finally { setBusy(false); }
  }
  const set = (key: string) => (event: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setDraft({ ...draft, [key]: event.target.value });
  const llm = (key: string, label: string, help: string, optional = '') => <label><span className="label-row">{label} <Help text={help} /></span><select value={draft[key] || ''} onChange={set(key)}>{optional && <option value="">{optional}</option>}{draft[key] && !data?.installed.ollama.some(name => name === draft[key] || name === `${draft[key]}:latest`) && <option value={draft[key]}>{draft[key]} (not installed)</option>}{data?.installed.ollama.map(name => <option key={name} value={name.replace(/:latest$/, '')}>{name}</option>)}</select></label>;
  return <><h2>Models & thresholds</h2>{error && <p className="error-banner">{error}</p>}
    {!data ? <div className="loading"><LoaderCircle className="spin" />Loading…</div> : <form className="preview-form" onSubmit={save}>
      {!data.installed.ollama_available && <p className="speaker-warning">The local Ollama service is not reachable, so language-model choices cannot be checked or changed. Start Ollama and reload.</p>}
      <label><span className="label-row">Transcription model <Help text="A faster-whisper model in the local models folder. Larger models are more accurate and slower." /></span><select value={draft.whisper_model || ''} onChange={set('whisper_model')}>{draft.whisper_model && !data.installed.whisper.includes(draft.whisper_model) && <option value={draft.whisper_model}>{draft.whisper_model}</option>}{data.installed.whisper.map(name => <option key={name}>{name}</option>)}</select></label>
      <div className="form-two">{llm('extraction_model', 'Extraction model', 'Local model that extracts decisions, owners, deadlines, tasks and dependencies.')}{llm('verifier_model', 'Verifier model', 'Local model that decides whether a later statement updates an earlier decision.')}</div>
      <div className="form-two">{llm('embedding_model', 'Embedding model', 'Optional local embedding model for semantic retrieval. Without one, TF-IDF keyword retrieval is used.', 'None (TF-IDF retrieval)')}{llm('task_model', 'Task model', 'Optional separate pass that finds work people are given or promise, then checks each one. Use the fine-tuned focused model (decisiontrail-focused3-ep2). Off when set to None.', 'None (tasks only from decisions)')}</div>
      <label><span className="label-row">Tracking across meetings <Help text="How later meetings update earlier decisions. One check per decision: for each open decision, the passages of the new meeting most like it are read together and give at most one update per meeting. One check per statement: every statement is matched against the open decisions on its own (the method before 19 December). Tasks are always matched statement by statement." /></span><select value={draft.linking_method || 'statement'} onChange={set('linking_method')}><option value="decision">One check per decision</option><option value="statement">One check per statement</option></select></label>
      {draft.linking_method === 'decision' ? <div className="form-two">{llm('tracking_model', 'Decision tracking model', 'Model for the one-check-per-decision step. On the team\'s 12 scripted meetings qwen2.5:7b found 38 of 60 updates (45% of its updates right), against 18 for the old method with 1.5B; it takes about 20 seconds per open decision on a 4 GB graphics card. Blank uses the verifier model.', 'Same as verifier model')}</div> : null}
      <div className="form-two"><label><span className="label-row">Similarity threshold <Help text="Minimum retrieval similarity (0–1) for a past decision to be considered a candidate." /></span><input className="text-input" type="number" min={0} max={1} step={0.01} value={draft.similarity_threshold || ''} onChange={set('similarity_threshold')} /></label><label><span className="label-row">Confidence threshold <Help text="Verifier confidence (0–1) needed to apply a status change automatically. Lower confidence goes to the review queue." /></span><input className="text-input" type="number" min={0} max={1} step={0.01} value={draft.confidence_threshold || ''} onChange={set('confidence_threshold')} /></label></div>
      <div className="form-two">{llm('decision_line_model', 'Decision line model', 'Optional first step: the fine-tuned focused model (decisiontrail-focused3-ep2) checks every line for a settled decision, and only the lines it marks go to the extraction model. Marked lines without a written decision go to the review queue. Slower (about 1–2 seconds per line on this GPU). When set, the decision detector below is not used.', 'None (detector or full windows)')}<label><span className="label-row">Decision line cut-off <Help text="How sure the decision line model must be (0–1). 0.5 is its own yes/no answer. On untouched AMI test meetings: 0.5 gave 63% precision and 63% recall; 0.3 gave 48% and 89%." /></span><input className="text-input" type="number" min={0} max={1} step={0.05} value={draft.decision_line_threshold || ''} onChange={set('decision_line_threshold')} /></label></div>
      {draft.decision_line_model ? <div className="form-two"><label><span className="label-row">Review cut-off <Help text="Lines the decision line model is unsure about (from this value up to the cut-off) go to the review queue as possible decisions instead of being saved. Set it to the cut-off or higher to turn this off. On 10 untouched AMI test meetings, review from 0.4 added about 6 items per meeting, half of them real decisions, and raised the share of decisions found from 62% to 74% (0.3: 20 items per meeting, 86%)." /></span><input className="text-input" type="number" min={0} max={1} step={0.05} value={draft.decision_line_review_threshold || ''} onChange={set('decision_line_review_threshold')} /></label></div> : null}
      {draft.decision_line_model ? <p className="caption">The decision detector is not used while a decision line model is set.</p> : <DetectorSettings data={data} draft={draft} setDraft={setDraft} />}
      <label className="checkbox-label"><input type="checkbox" checked={draft.verify_extraction === 'true'} onChange={event => setDraft({ ...draft, verify_extraction: String(event.target.checked) })} />Double-check extracted decisions <Help text="Runs a second local pass with the verifier model that rejects suggestions whose quoted lines show a question, an open suggestion or an opinion rather than an agreed decision. Fewer wrong suggestions, slower extraction." /></label>
      <dl className="settings-rows"><div><dt>Device</dt><dd>{data.device} · {data.compute_type}</dd></div></dl><p className="caption">{data.device_note}</p>
      {problem && <p className="error-banner" role="alert">{problem}</p>}{notice && <p className="success-notice" role="status">{notice}</p>}
      <div className="form-buttons"><button className="primary" disabled={busy}>{busy ? <LoaderCircle className="spin" size={16} /> : <Check size={16} />}Save settings</button><button type="button" className="secondary" onClick={reload}><RefreshCw size={15} />Reload</button></div>
    </form>}</>;
}

const percent = (value: number | null | undefined) => value === null || value === undefined ? '—' : `${Math.round(value * 100)}%`;

function DetectorSettings({ data, draft, setDraft }: { data: AdminSettings; draft: Record<string, string>; setDraft: (value: Record<string, string>) => void }) {
  const detector = data.detector;
  if (!detector?.installed) return <p className="caption">Decision detector: not installed{detector?.folder ? ` (expected in ${detector.folder})` : ''}. Extraction reads every 20-line window with the extraction model.</p>;
  return <div className="settings-detector">
    <label className="checkbox-label"><input type="checkbox" checked={draft.use_detector !== 'false'} onChange={event => setDraft({ ...draft, use_detector: String(event.target.checked) })} />Two-step extraction with the decision detector <Help text="A local classifier first marks the lines that record a decision; only those passages go to the extraction model. Flagged passages without a written decision go to the review queue as possible decisions." /></label>
    <dl className="settings-rows"><div><dt>Validated threshold</dt><dd>{detector.threshold}</dd></div>{Object.entries(detector.test || {}).map(([name, score]) => <div key={name}><dt>Test meetings ({name === 'mock' ? 'software projects' : 'AMI'})</dt><dd>precision {percent(score.precision)} · recall {percent(score.recall)} · {score.gold_decisions} decisions</dd></div>)}</dl>
    <label>Detector threshold override <small>blank uses the validated value</small><input className="text-input" type="number" min={0} max={1} step={0.01} value={draft.detector_threshold || ''} onChange={event => setDraft({ ...draft, detector_threshold: event.target.value })} /></label>
  </div>;
}

function UsersAdmin({ self }: { self: string }) {
  const { data, error, setData } = useLoad<{ id: string; name: string; email: string; is_admin: boolean; created_at: number | string }[]>('/api/admin/users');
  const [problem, setProblem] = useState('');
  async function toggle(id: string, value: boolean) { setProblem(''); try { setData(await api('/api/admin/users/' + id, jsonBody('PATCH', { is_admin: value }))); } catch (failure) { setProblem((failure as Error).message); } }
  return <><h2>Accounts on this computer</h2><p>Administrators manage models, thresholds and backups. At least one administrator must remain.</p>{(error || problem) && <p className="error-banner">{error || problem}</p>}
    <div className="table-wrap"><table><thead><tr><th>NAME</th><th>EMAIL</th><th>CREATED</th><th>ADMINISTRATOR</th></tr></thead><tbody>{(data || []).map(account => <tr key={account.id}><td>{account.name}{account.id === self ? ' (you)' : ''}</td><td>{account.email}</td><td>{day(typeof account.created_at === 'number' ? new Date(account.created_at * 1000).toISOString() : account.created_at)}</td><td><label className="checkbox-label"><input type="checkbox" checked={account.is_admin} onChange={event => void toggle(account.id, event.target.checked)} />{account.is_admin ? 'Yes' : 'No'}</label></td></tr>)}</tbody></table></div></>;
}

function BackupsAdmin() {
  const { data, error, reload } = useLoad<{ backups: Backup[]; maintenance: boolean; last_automatic: string | null }>('/api/admin/backups');
  const [busy, setBusy] = useState(''); const [problem, setProblem] = useState(''); const [notice, setNotice] = useState('');
  const [restoring, setRestoring] = useState<Backup | null>(null);
  async function create() { setBusy('create'); setProblem(''); setNotice(''); try { const entry = await api<Backup>('/api/admin/backups', { method: 'POST' }); setNotice(`Backup ${entry.name} created and verified.`); reload(); } catch (failure) { setProblem((failure as Error).message); } finally { setBusy(''); } }
  async function remove(name: string) { setBusy(name); setProblem(''); try { await api(`/api/admin/backups/${encodeURIComponent(name)}`, { method: 'DELETE' }); reload(); } catch (failure) { setProblem((failure as Error).message); } finally { setBusy(''); } }
  return <><h2>Backups</h2><p>A backup is a ZIP of the database, recordings and transcripts with a checksum manifest. A daily automatic backup runs when the newest one is more than 24 hours old.</p>
    <div className="form-buttons"><button className="primary" disabled={busy !== ''} onClick={() => void create()}>{busy === 'create' ? <LoaderCircle className="spin" size={16} /> : <Database size={16} />}Create backup now</button><span className="caption">Last automatic backup: {data?.last_automatic ? stamp(data.last_automatic) : 'none yet'}</span></div>
    {(error || problem) && <p className="error-banner" role="alert">{error || problem}</p>}{notice && <p className="success-notice" role="status">{notice}</p>}
    <div className="table-wrap"><table><thead><tr><th>BACKUP</th><th>KIND</th><th>SIZE</th><th>CONTENTS</th><th>CHECK</th><th><span className="sr-only">Actions</span></th></tr></thead><tbody>{(data?.backups || []).map(entry => <tr key={entry.name}><td>{entry.name}<small className="cell-caption">{stamp(entry.created_at || entry.modified_at)}</small></td><td>{entry.kind || '—'}</td><td>{(entry.size_bytes / 1024 / 1024).toFixed(1)} MB</td><td>{entry.counts ? `${entry.counts.meetings ?? 0} meetings · ${entry.counts.decisions ?? 0} decisions` : '—'}</td><td>{entry.status === 'verified' ? 'Verified' : <span className="overdue-date" title={entry.error}>Damaged</span>}</td><td><div className="form-buttons"><button className="secondary compact" disabled={entry.status !== 'verified' || busy !== ''} onClick={() => setRestoring(entry)}>Restore</button><button className="icon-button" aria-label={`Delete ${entry.name}`} disabled={busy !== ''} onClick={() => void remove(entry.name)}><Trash2 size={15} /></button></div></td></tr>)}</tbody></table>{data && !data.backups.length && <p className="caption padded-panel">No backups yet.</p>}</div>
    {restoring && <RestoreDialog backup={restoring} close={() => setRestoring(null)} done={message => { setRestoring(null); setNotice(message); reload(); }} />}</>;
}

function RestoreDialog({ backup, close, done }: { backup: Backup; close: () => void; done: (message: string) => void }) {
  const [typed, setTyped] = useState(''); const [busy, setBusy] = useState(false); const [problem, setProblem] = useState('');
  async function restore() {
    setBusy(true); setProblem('');
    try { await api(`/api/admin/backups/${encodeURIComponent(backup.name)}/restore`, jsonBody('POST', { confirm: true })); done(`Restored ${backup.name}. A pre-restore snapshot of the previous data was kept.`); window.setTimeout(() => window.location.reload(), 1500); }
    catch (failure) { setProblem((failure as Error).message); setBusy(false); }
  }
  return <Dialog eyebrow="RESTORE BACKUP" title={`Restore ${backup.name}?`} close={close}><div className="preview-form">
    <p className="speaker-warning">All current meetings, decisions, tasks and recordings are replaced by this backup ({backup.counts?.meetings ?? 0} meetings, {backup.counts?.decisions ?? 0} decisions). Other users are paused during the restore. A snapshot of the current data is taken first, and the restore rolls back if it fails.</p>
    <label>Type RESTORE to confirm<input className="text-input" value={typed} onChange={event => setTyped(event.target.value)} /></label>
    {problem && <p className="error-banner" role="alert">{problem}</p>}
    <div className="dialog-actions"><button className="secondary" disabled={busy} onClick={close}>Cancel</button><button className="danger-button" disabled={busy || typed !== 'RESTORE'} onClick={() => void restore()}>{busy ? <LoaderCircle className="spin" size={16} /> : <RefreshCw size={16} />}{busy ? 'Restoring…' : 'Restore backup'}</button></div></div></Dialog>;
}

function SystemAudit() {
  const { data, error } = useLoad<{ id: string; action: string; entity_type: string; entity_id: string; actor_name: string | null; created_at: string; reason: string | null; new: unknown }[]>('/api/admin/audit');
  return <><h2>System audit log</h2><p>Settings changes, administrator changes and backups.</p>{error && <p className="error-banner">{error}</p>}
    <div className="table-wrap"><table><thead><tr><th>WHEN</th><th>WHO</th><th>WHAT</th><th>DETAILS</th></tr></thead><tbody>{(data || []).map(row => <tr key={row.id}><td>{stamp(row.created_at)}</td><td>{row.actor_name || 'System'}</td><td>{row.entity_type} {row.action.replaceAll('_', ' ')}</td><td><small>{row.entity_type === 'settings' ? JSON.stringify(row.new) : row.entity_id}{row.reason ? ` · ${row.reason}` : ''}</small></td></tr>)}</tbody></table></div></>;
}

// ----- Help (UC guidance) --------------------------------------------------------------

export function LiveGuide({ upload }: { upload: () => void }) {
  const { navigate } = useWorkspace();
  const flow = [
    ['01', 'Capture the conversation', 'Upload English audio (WAV, MP3, M4A…) up to 500 MB, or a TXT/SRT transcript. Give the meeting date and participants: deadlines like “next Friday” are resolved from the meeting date.'],
    ['02', 'Name the speakers', 'Speakers are found as anonymous labels. Listen to the clips, choose who each label is (or Unknown), then Save mapping. Extraction starts after the mapping is saved.'],
    ['03', 'Decisions are extracted locally', 'The local model finds decisions with owner, deadline, reason, tasks and dependencies, each linked to the sentence that supports it. Unclear owners and invalid model output go to the review queue.'],
    ['04', 'Later meetings update earlier decisions', 'Each new statement is compared with open decisions from earlier meetings. A verified progress, risk, blocker, postponement, completion, cancellation or replacement changes the status with evidence.'],
    ['05', 'Review what is uncertain', 'Low-confidence links, transitions outside the lifecycle and conflicts with manual edits wait for a Project Manager in the review queue.'],
    ['06', 'Follow up', 'Alerts flag At Risk, Blocked, Delayed and overdue decisions and new task assignments. The graph shows what depends on what.'],
  ];
  return <><Heading eyebrow="HELP" title="Help & getting started" description="From a meeting statement to an explained decision status." />
    <div className="two-columns"><section className="panel padded-panel"><h2 className="small-heading">How DecisionTrail works</h2>{flow.map(([n, title, text]) => <div className="guide-step" key={n}><span>{n}</span><div><h3>{title}</h3><p>{text}</p></div></div>)}</section>
      <div><section className="panel padded-panel"><h2 className="small-heading">Decision statuses</h2><dl className="settings-rows">{[['Active', 'Agreed and on track.'], ['At Risk', 'A risk was raised, or an upstream dependency is Blocked/Cancelled/Superseded (derived, dashed outline).'], ['Blocked', 'Cannot proceed until something changes.'], ['Delayed', 'A postponement was stated; the deadline moves.'], ['Completed', 'Done. Final.'], ['Cancelled', 'Dropped. Final.'], ['Superseded', 'Replaced by another decision. Final.']].map(([status, text]) => <div key={status}><dt><StatusPill value={status} /></dt><dd>{text}</dd></div>)}</dl><p className="caption"><CalendarDays size={13} /> Overdue is a flag on an open decision whose deadline has passed, not a status. Final decisions are reopened only manually, with a reason.</p></section>
        <section className="panel padded-panel spaced-panel"><h2 className="small-heading">Go to</h2><div className="guide-links">{[['meetings', 'Meetings'], ['decisions', 'Decisions'], ['tasks', 'Tasks'], ['review', 'Review queue'], ['alerts', 'Alerts'], ['graph', 'Dependency graph']].map(([id, label]) => <button key={id} onClick={() => navigate(id as never)}>{label}<ArrowRight size={14} /></button>)}</div><button className="primary" onClick={upload}><Plus size={15} />New meeting</button></section></div></div>
    <div className="rule-note"><ShieldCheck size={18} /><p>All inference on meetings runs on this computer. There is no hosted transcription or language-model fallback.</p></div></>;
}



export function LiveDrawer({ panel, close, user, meetings }: { panel: { kind: string; id: string }; close: () => void; user: User; meetings: MeetingOption[] }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => { const element = ref.current; element?.showModal(); return () => element?.close(); }, []);
  useEffect(() => { ref.current?.scrollTo(0, 0); }, [panel.id]);
  const depth = window.history.state?.panelDepth || 0;
  return <dialog ref={ref} className="record-drawer" aria-label="Record details" onCancel={event => { event.preventDefault(); close(); }}>
    <div className="drawer-top"><button className="text-action" onClick={() => depth > 1 ? window.history.back() : close()}><ArrowLeft size={15} />{depth > 1 ? 'Previous record' : 'Back'}</button><button className="icon-button" aria-label="Close record" onClick={close}><X size={19} /></button></div>
    <div className="drawer-body">{panel.kind === 'decision' ? <DecisionRecord key={panel.id} id={panel.id} close={close} /> : panel.kind === 'task' ? <TaskRecord key={panel.id} id={panel.id} user={user} meetings={meetings} close={close} /> : <p className="caption">This record is not available.</p>}</div>
  </dialog>;
}
