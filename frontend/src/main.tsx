import React, { useEffect, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { ArrowDownToLine, ArrowLeft, ArrowUpRight, AudioLines, Check, ChevronRight, Clock3, FileAudio, FileText, GitCompareArrows, Headphones, LoaderCircle, Mic2, Plus, RefreshCw, Search, ShieldCheck, Upload, X, Menu, Bell, Trash2 } from 'lucide-react';
import './styles.css';
import { AuthGate, type User } from './auth';
import { BrandLogo } from './brand';
import { pageIcons } from './project-ui';
import { AlertBell, Help, LiveAlerts, LiveDecisions, LiveDrawer, LiveGuide, LiveOverview, LiveReview, LiveSettings, LiveTasks, StatusPill, announce, day } from './live';
import { lazy, Suspense } from 'react';
const LiveGraph = lazy(() => import('./graph').then(module => ({ default: module.LiveGraph })));
import { navigation, type Page } from './project-data';
import { WorkspaceProvider, useWorkspace, useWorkspaceLocation, useViewState, type Panel } from './workspace';
import { CommandMenu } from './workspace-ui';
import { api, background, jsonBody } from './api';
import { AssigneeField, CreateProjectDialog, ProjectSwitcher, ReassignmentFlag, TeamScreen, type Assignment, type Member, type Project } from './team';
import './workspace.css';
import './ui.css';
import { DecisionHistory } from './history';

type Segment = { id: number; start: number | null; end: number | null; text: string; speaker_id?: string | null };
type MeetingDecision = {
  id: string; meeting_id: string; text: string; owner: string; owner_user_id: string | null;
  needs_reassignment: number; deadline: string | null;
  reason: string | null; evidence_segment_id: number; evidence_text: string;
  evidence_start: number | null; evidence_end: number | null; status: string; source: string;
  owner_flag?: string | null; deadline_unclear?: number; deadline_text?: string | null; confidence?: number | null;
  extraction_model?: string | null;
};
type MeetingTask = {
  id: string; meeting_id: string; decision_id: string | null; title: string;
  description: string; assignee: string; assignee_user_id: string | null; needs_reassignment: number;
  due_date: string | null;
  status: 'To Do' | 'In Progress' | 'Blocked' | 'Completed' | 'Cancelled'; source: string;
};
type SpeakerSample = { segment_id: number; text: string; start: number | null; end: number | null };
type MeetingSpeaker = {
  speaker_id: string; name: string | null; member_user_id: string | null; sample_segment_id: number;
  sample_text: string; start: number | null; end: number | null;
  utterances: number; talk_seconds: number; samples: SpeakerSample[];
};
type ExtractedTask = {
  title: string; evidence_segment_id: number; assignee: string | null; due_date: string | null;
};
type ExtractedDependency = { target: string; evidence_segment_id: number };
type ExtractedDecision = {
  text: string; evidence_segment_ids: number[]; owner: string | null;
  deadline: string | null; reason: string | null; tasks: ExtractedTask[];
  dependencies: ExtractedDependency[];
};
type Meeting = {
  id: string; title: string; filename: string; created_at: string;
  status: 'queued' | 'processing' | 'completed' | 'failed'; stage: string;
  progress: number; size_bytes: number; duration: number | null;
  processing_seconds: number | null; error: string | null; model: string;
  source_type: 'audio' | 'text';
  project_id: string; owner_id: string | null; uploaded_by_name?: string | null;
  viewer_role?: 'manager' | 'member';
  segments?: Segment[];
  speaker_count?: number | null; speaker_job?: 'queued' | 'processing' | 'failed' | null;
  speaker_progress?: number; speaker_error?: string | null; diarization?: string | null;
  diarized_at?: string | null; diarization_available?: boolean;
  pipeline?: string | null; pipeline_label?: string; pipeline_error?: string | null; meeting_date?: string | null;
  participants?: string[]; mapping_saved_at?: string | null; fallback_device?: string | null;
  extraction_model?: string | null; extracted_at?: string | null;
  linking_summary?: LinkingSummary | null;
};
type LinkingSummary = { decisions?: number; tasks?: number; dependencies?: number; review_items?: number; failed_windows?: number; model?: string;
  linking?: { statements?: number; candidates?: number; applied?: number; review_items?: number; task_links?: number; retriever?: string; verifier?: string | null } };
const BUSY_PIPELINE = ['extraction_queued', 'extracting', 'linking'];
const pipelineBusy = (m: Meeting) => BUSY_PIPELINE.includes(m.pipeline || '');
const identifying = (m: Meeting) => m.speaker_job === 'queued' || m.speaker_job === 'processing';
type Health = { worker_online: boolean; model: string; device: string };
const active = (m: Meeting) => ['queued', 'processing'].includes(m.status);
const time = (seconds: number | null) => {
  if (seconds === null) return 'No timestamp';
  const n = Math.floor(seconds);
  return n >= 3600 ? `${Math.floor(n / 3600)}:${String(Math.floor(n / 60) % 60).padStart(2, '0')}:${String(n % 60).padStart(2, '0')}` : `${Math.floor(n / 60)}:${String(n % 60).padStart(2, '0')}`;
};
const date = (value: string) => new Intl.DateTimeFormat(undefined, { month: 'short', day: 'numeric', year: 'numeric' }).format(new Date(value));

const assignmentOf = (userId: string | null, name: string | null): Assignment => ({ userId, name: name && name !== 'Unassigned' ? name : '' });
const assignmentPayload = (value: Assignment) => value.userId ? { user_id: value.userId, name: value.name } : { user_id: null, name: value.name.trim() || 'Unassigned' };
const matchMember = (members: Member[], name: string | null) => members.find(member => name && member.name.toLowerCase() === name.trim().toLowerCase()) || null;

function Badge({ status, meeting }: { status: Meeting['status']; meeting?: Meeting }) {
  const label = meeting?.pipeline_label || ({ queued: 'Queued', processing: 'Transcribing', completed: 'Ready', failed: 'Needs attention' })[status];
  const tone = status === 'failed' || meeting?.pipeline === 'extraction_pending' ? 'failed' : status !== 'completed' || (meeting && pipelineBusy(meeting)) ? 'processing' : meeting?.pipeline === 'awaiting_mapping' ? 'queued' : 'completed';
  return <span className={`badge ${tone}`} title={meeting?.pipeline_error || undefined}><span />{label}</span>;
}

function App({ user, onSignOut }: { user: User; onSignOut: () => Promise<void> }) {
  const [meetings, setMeetings] = useState<Meeting[]>([]);
  const [health, setHealth] = useState<Health | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState('');
  const { location, go, closePanel } = useWorkspaceLocation();
  const page = location.page;
  const selectedId = location.meeting || null;
  const [menuOpen, setMenuOpen] = useState(false);
  const [commandOpen, setCommandOpen] = useState(false);
  const meetingCache = useRef(new Map<string, Meeting>());
  const deletedIds = useRef(new Set<string>());
  const mainRef = useRef<HTMLElement>(null);
  const [detailRevision, setDetailRevision] = useState(0);
  const projectRef = useRef<string | null>(null);
  const [selected, setSelected] = useState<Meeting | null>(null);
  const [query, setQuery] = useState('');
  const [filter, setFilter] = useState('all');
  const [showUpload, setShowUpload] = useState(false);
  const [importPreview, setImportPreview] = useState(false);
  const [deleting, setDeleting] = useState<Meeting | null>(null);
  const [notice, setNotice] = useState('');
  const [projects, setProjects] = useState<Project[] | null>(null);
  const [projectId, setProjectId] = useState<string | null>(null);
  const [creatingProject, setCreatingProject] = useState(false);
  const project = projects?.find(item => item.id === projectId) || null;
  projectRef.current = projectId;
  const isManager = project?.role === 'manager';
  async function loadProjects(preferred?: string) {
    const list = await api<Project[]>('/api/projects');
    setProjects(list);
    setProjectId(current => {
      const wanted = preferred || current;
      return list.some(item => item.id === wanted) ? wanted! : list[0]?.id || null;
    });
  }
  async function refreshProjects(preferred?: string) {
    try { await loadProjects(preferred); } catch (e) { setError((e as Error).message); }
  }
  function selectProject(id: string) {
    if (id === projectId) return;
    setProjectId(id); setMeetings([]); setLoaded(false); setQuery(''); setFilter('all');
    if (selectedId) go({ page: 'meetings' });
  }
  useEffect(() => { void refreshProjects(); }, []);
  useEffect(() => { if (!notice) return; const timer=setTimeout(() => setNotice(''),5000); return () => clearTimeout(timer); }, [notice]);
  function navigate(next: Page) { go({ page: next }); setMenuOpen(false); }
  function openPanel(kind: Panel['kind'], id: string) { go({ ...location, panel: { kind, id } }); setCommandOpen(false); }
  const actions = { navigate, openDecision: (id:string) => openPanel('decision',id), openTask: (id:string) => openPanel('task',id), openExampleMeeting: (id:string) => openPanel('example-meeting',id),
    openMeetingAt: (id: string, seconds: number | null) => { go({ page: 'meetings', meeting: id, at: seconds ?? undefined }); setMenuOpen(false); setCommandOpen(false); } };
  useEffect(() => {
    function shortcuts(e: KeyboardEvent) {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); setCommandOpen(v => !v); }
      if (e.key === 'Escape') setMenuOpen(false);
    }
    window.addEventListener('keydown', shortcuts);
    return () => window.removeEventListener('keydown', shortcuts);
  }, []);
  useEffect(() => {
    if (!menuOpen) return;
    document.querySelector<HTMLButtonElement>('.sidebar .nav-item.selected')?.focus();
    const previous = document.body.style.overflow; document.body.style.overflow = 'hidden';
    function trap(e: KeyboardEvent) {
      if (e.key !== 'Tab') return;
      const items = Array.from(document.querySelectorAll<HTMLElement>('.sidebar a,.sidebar button'));
      const first = items[0], last = items[items.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last?.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first?.focus(); }
    }
    document.addEventListener('keydown',trap);
    return () => { document.body.style.overflow = previous; document.removeEventListener('keydown',trap); document.querySelector<HTMLButtonElement>('.mobile-menu')?.focus({preventScroll:true}); };
  }, [menuOpen]);
  useEffect(() => { window.scrollTo(0,0); }, [page,selectedId]);

  useEffect(() => {
    if (projects === null) return;
    let alive = true; let timer: ReturnType<typeof setTimeout>; let busy = false;
    const controller = new AbortController();
    async function refresh() {
      clearTimeout(timer);
      if (document.hidden || busy) return;
      busy = true; let pending = false;
      try {
        const listing = projectId ? background<Meeting[]>(`/api/meetings?project_id=${encodeURIComponent(projectId)}`, {signal:controller.signal}) : Promise.resolve([] as Meeting[]);
        const [list, status] = await Promise.all([listing, background<Health>('/api/health', {signal:controller.signal})]);
        pending = list.some(m => active(m) || pipelineBusy(m));
        if (alive) {
          const retained = list.filter(m => !deletedIds.current.has(m.id));
          setMeetings(previous => JSON.stringify(previous) === JSON.stringify(retained) ? previous : retained);
          setHealth(previous => JSON.stringify(previous) === JSON.stringify(status) ? previous : status);
          setLoaded(true); setError('');
        }
      } catch (e) { if (alive && !controller.signal.aborted) { setError('Unable to refresh your workspace. Retrying in the background.'); setLoaded(true); } }
      finally { busy = false; if (alive) timer = setTimeout(refresh, pending ? 2500 : 30000); }
    }
    const resume = () => { if (!document.hidden) refresh(); else clearTimeout(timer); };
    document.addEventListener('visibilitychange', resume); window.addEventListener('focus', resume); window.addEventListener('meeting-uploaded', resume);
    refresh();
    return () => { alive = false; clearTimeout(timer); controller.abort(); document.removeEventListener('visibilitychange',resume); window.removeEventListener('focus',resume); window.removeEventListener('meeting-uploaded',resume); };
  }, [projectId, projects === null]);

  useEffect(() => {
    if (!selectedId) return;
    const cached = meetingCache.current.get(selectedId);
    setSelected(cached || null);
    let alive = true; let timer: ReturnType<typeof setTimeout>;
    const controller = new AbortController();
    async function refresh() {
      try {
        const result = await background<Meeting>(`/api/meetings/${selectedId}`, {signal:controller.signal});
        if (alive && !deletedIds.current.has(result.id)) {
          if (result.project_id !== projectRef.current) { projectRef.current = result.project_id; setProjectId(result.project_id); }
          meetingCache.current.set(result.id,result); setSelected(result);
          setMeetings(previous => previous.map(m => m.id === result.id ? {...m,...result,segments:undefined} : m));
          if (active(result) || identifying(result)) timer = setTimeout(refresh,1500);
          else if (pipelineBusy(result)) timer = setTimeout(refresh,3000);
        }
      } catch (e) { if (alive && !controller.signal.aborted) {
        if ((e as Error).message === 'Meeting not found') { meetingCache.current.delete(selectedId!); setSelected(null); go({page:'meetings'},true); setNotice('This meeting is no longer available.'); }
        else setError((e as Error).message);
      } }
    }
    refresh();
    return () => { alive = false; clearTimeout(timer); controller.abort(); };
  }, [selectedId,detailRevision]);

  function openMeeting(id: string) { setSelected(meetingCache.current.get(id) || null); go({ page:'meetings', meeting:id }); setMenuOpen(false); setCommandOpen(false); }
  const finished = meetings.filter(m => m.status === 'completed');
  const minutes = Math.round(finished.reduce((total, m) => total + (m.duration || 0), 0) / 60);
  const visible = meetings.filter(m => (filter === 'all' || (filter === 'processing' ? active(m) : m.status === filter)) && `${m.title} ${m.filename}`.toLowerCase().includes(query.toLowerCase()));

  return <WorkspaceProvider actions={actions}><div className={`app-shell ${menuOpen ? 'navigation-open' : ''}`}>
    {menuOpen && <button className="navigation-scrim" aria-label="Close navigation" onClick={() => setMenuOpen(false)} />}
    <aside className="sidebar" id="workspace-navigation">
      <a href="#overview" className="brand" onClick={e => { e.preventDefault(); navigate('overview'); }}><BrandLogo light /></a>
      <ProjectSwitcher projects={projects || []} projectId={projectId} onSelect={selectProject} onCreate={() => { setCreatingProject(true); setMenuOpen(false); }} />
      <nav aria-label="Main navigation">
        {['WORKSPACE', 'INTELLIGENCE', 'MANAGE'].map(group => <div className="nav-group" key={group}><div className="workspace-label">{group}</div>{navigation.filter(n => n.group === group).map(n => { const Icon = pageIcons[n.id]; return <button key={n.id} aria-label={n.title} aria-current={page === n.id ? 'page' : undefined} className={page === n.id ? 'nav-item selected' : 'nav-item'} onClick={() => navigate(n.id)}><Icon size={17} /><span>{n.title}</span>{n.id === 'meetings' && <span className="nav-count">{meetings.length}</span>}</button>; })}</div>)}
      </nav>
      <div className="workspace-user"><span className="avatar">{user.name.slice(0, 2).toUpperCase()}</span><div><strong>{user.name}</strong><small title={user.email}>{user.email}</small></div></div>
    </aside>
    <div className="main-shell">
      <header className="topbar"><div className="topbar-left"><button className="mobile-menu icon-button" aria-label="Open navigation" aria-expanded={menuOpen} aria-controls="workspace-navigation" onClick={() => setMenuOpen(v => !v)}><Menu size={20} /></button><div className="breadcrumb"><button onClick={() => navigate(selectedId ? 'meetings' : 'overview')}>{selectedId ? 'Meetings' : 'Workspace'}</button><ChevronRight size={13} /><span>{selectedId ? selected?.title || 'Meeting' : navigation.find(n => n.id === page)?.title}</span></div></div><div className="topbar-account"><button className="workspace-search-trigger" aria-label="Search workspace" onClick={() => setCommandOpen(true)}><Search size={16} /><span>Search anything…</span><kbd>Ctrl K</kbd></button><AlertBell projectId={projectId} onOpen={() => navigate('alerts')} /><button className="global-upload primary" disabled={!projectId} title={projectId ? undefined : 'Create or join a project first'} onClick={() => setShowUpload(true)}><Plus size={16} /><span>New meeting</span></button><button className="signout-button" onClick={async () => { try { await onSignOut(); } catch { setError('Could not sign out. Please try again.'); } }}>Sign out</button></div></header>
      <main ref={mainRef}>
        {notice && <div className="success-notice" role="status">{notice}<button className="icon-button" aria-label="Dismiss notification" onClick={() => setNotice('')}><X size={15} /></button></div>}
        {error && <div className="error-banner" role="alert">{error}</div>}
        {page === 'meetings' && health && !health.worker_online && <div className="notice">Transcription is temporarily unavailable. Your recordings will stay queued until processing resumes.</div>}
        {page === 'members' ? <TeamScreen user={user} project={project} onProjectsChanged={() => refreshProjects()} onCreateProject={() => setCreatingProject(true)} />
          : page === 'overview' ? <LiveOverview key={projectId} user={user} projectId={projectId} projectName={project?.name} upload={() => setShowUpload(true)} openMeeting={openMeeting} recentMeetings={meetings} />
          : page === 'decisions' ? <LiveDecisions key={projectId} projectId={projectId} isManager={isManager} />
          : page === 'tasks' ? <LiveTasks key={projectId} projectId={projectId} user={user} isManager={isManager} meetings={meetings} />
          : page === 'graph' ? projectId ? <Suspense fallback={<div className="loading">Loading the project graph…</div>}><LiveGraph key={projectId} projectId={projectId} isManager={isManager} /></Suspense> : null
          : page === 'alerts' ? <LiveAlerts key={projectId} projectId={projectId} />
          : page === 'review' ? <LiveReview key={projectId} projectId={projectId} isManager={isManager} />
          : page === 'settings' ? <LiveSettings user={user} projectName={project?.name} model={health?.model} workerOnline={health?.worker_online || false} />
          : page === 'guide' ? <LiveGuide upload={() => setShowUpload(true)} /> : selectedId ? selected && selected.id === selectedId ? <MeetingDetail key={selected.id} meeting={selected} userId={user.id} jumpTo={location.at} onChanged={updated => { if (updated) { meetingCache.current.set(updated.id, updated); setSelected(updated); } setDetailRevision(v => v + 1); }} onDelete={() => setDeleting(selected)} onBack={() => navigate('meetings')} onRetry={async () => {
          try { const result = await api<Meeting>(`/api/meetings/${selected.id}/retry`, { method: 'POST' }); meetingCache.current.set(result.id,result); setSelected(result); setDetailRevision(v => v + 1); } catch (e) { setError((e as Error).message); }
        }} /> : <div className="loading"><LoaderCircle className="spin" />Loading meeting…</div> : <>
          <section className="page-heading"><div><h1>Meetings</h1><p>{project ? <>Recordings and transcripts in <strong>{project.name}</strong>, visible to its {project.member_count} {project.member_count === 1 ? 'member' : 'members'}.</> : 'Create or join a project to add meetings.'}</p></div></section>
          <div className="meeting-input-modes"><span className="subtle-chip live-chip"><AudioLines size={13} />Audio upload · Available</span><button disabled={!projectId} onClick={() => setImportPreview(true)} title="Import a UTF-8 TXT or SRT transcript"><FileText size={13} />Import text transcript <span>Available</span></button></div>
          <section className="library">
            <div className="section-heading"><h2>All meetings <span>{meetings.length}</span></h2><label className="search"><Search size={17} /><input aria-label="Search meetings" placeholder="Search meetings…" value={query} onChange={e => setQuery(e.target.value)} /></label></div>
            <div className="filter-row" role="group" aria-label="Filter meetings">{[['all', 'All meetings'], ['completed', 'Ready'], ['processing', 'In progress'], ['failed', 'Needs attention']].map(([value, label]) => <button key={value} className={filter === value ? 'filter active' : 'filter'} onClick={() => setFilter(value)}>{label}</button>)}</div>
            {!loaded ? <div className="loading"><LoaderCircle className="spin" />Loading your meetings…</div> : visible.length ? <div className="table-wrap"><table><thead><tr><th>MEETING</th><th>MEETING DATE</th><th>DURATION</th><th>STATUS</th><th><span className="sr-only">Open</span></th></tr></thead><tbody>{visible.map(m => <tr key={m.id}><td><button className="meeting-link" onClick={() => openMeeting(m.id)}><span className="file-icon"><FileAudio size={21} /></span><span><strong>{m.title}</strong><small>{m.filename}{m.uploaded_by_name && project && project.member_count > 1 ? ` · Added by ${m.owner_id === user.id ? 'you' : m.uploaded_by_name}` : ''}</small></span></button></td><td>{date(m.meeting_date || m.created_at)}</td><td>{m.duration !== null ? time(m.duration) : '—'}</td><td><Badge status={m.status} meeting={m} /></td><td><div className="meeting-actions">{isManager && <button className="icon-button delete-icon" aria-label={`Delete ${m.title}`} onClick={() => setDeleting(m)}><Trash2 size={16} /></button>}<button className="icon-button" aria-label={`Open ${m.title}`} onClick={() => openMeeting(m.id)}><ChevronRight size={18} /></button></div></td></tr>)}</tbody></table></div> : <div className="empty-state"><div className="empty-art"><span /><span /><span /><span /><span /><span /><span /><span /><span /><span /><span /><span /><span /></div><h3>{meetings.length ? 'No matching meetings' : 'Every trail starts with a conversation'}</h3><p>{meetings.length ? 'Try another search or choose a different filter.' : 'Add your first recording to create a searchable, timestamped transcript.'}</p>{!meetings.length && projectId && <button className="secondary" onClick={() => setShowUpload(true)}><Plus size={16} />Upload your first meeting</button>}</div>}
          </section>

        </>}
      </main>
      <nav className="mobile-bottom-nav" aria-label="Quick navigation">{navigation.filter(n => ['overview','meetings','decisions','tasks'].includes(n.id)).map(n => { const Icon=pageIcons[n.id]; return <button key={n.id} aria-current={page===n.id ? 'page' : undefined} onClick={() => navigate(n.id)}><Icon size={19} /><span>{n.title}</span></button>; })}<button onClick={() => setMenuOpen(true)}><Menu size={19} /><span>More</span></button></nav>
    </div>
    {deleting && <DeleteMeetingDialog meeting={deleting} close={() => setDeleting(null)} confirm={async () => {
      const id=deleting.id;
      await api<void>(`/api/meetings/${id}`,{method:'DELETE'});
      deletedIds.current.add(id); meetingCache.current.delete(id);
      setMeetings(previous => previous.filter(m => m.id !== id));
      if (selectedId === id) { setSelected(null); go({page:'meetings'},true); }
      setDeleting(null); setNotice('Meeting deleted.');
      window.dispatchEvent(new Event('meeting-uploaded'));
    }} />}
    {creatingProject && <CreateProjectDialog close={() => setCreatingProject(false)} created={created => { setCreatingProject(false); void refreshProjects(created.id).then(() => { selectProject(created.id); setNotice(`Project “${created.name}” created. Add members from Team & access.`); }); }} />}
    {importPreview && projectId && <TranscriptImportDialog projectId={projectId} onClose={() => setImportPreview(false)} onImported={meeting => {
      setMeetings(previous => [meeting, ...previous]);
      setImportPreview(false);
      openMeeting(meeting.id);
      window.dispatchEvent(new Event('meeting-uploaded'));
    }} />}
    {showUpload && projectId && <UploadDialog projectId={projectId} onClose={() => setShowUpload(false)} onUploaded={m => { setMeetings(prev => [m, ...prev]); setShowUpload(false); openMeeting(m.id); window.dispatchEvent(new Event('meeting-uploaded')); }} />}
  </div>
    {commandOpen && <CommandMenu meetings={meetings} examples={false} close={() => setCommandOpen(false)} navigate={navigate} openMeeting={openMeeting} />}
    {location.panel && location.panel.kind !== 'example-meeting' && <LiveDrawer panel={location.panel} close={closePanel} user={user} meetings={meetings} />}
  </WorkspaceProvider>;
}

function DeleteMeetingDialog({meeting,close,confirm}:{meeting:Meeting;close:()=>void;confirm:()=>Promise<void>}) {
  const ref=useRef<HTMLDialogElement>(null);
  const [busy,setBusy]=useState(false); const [error,setError]=useState('');
  useEffect(()=>{const dialog=ref.current;dialog?.showModal();return()=>dialog?.close();},[]);
  return <dialog ref={ref} className="product-dialog delete-dialog" aria-labelledby="delete-title" aria-describedby="delete-description" onCancel={e=>{e.preventDefault();if(!busy)close();}}>
    <span className="delete-symbol"><Trash2 size={23} /></span><h2 id="delete-title">Delete meeting?</h2><p className="delete-meeting-name">{meeting.title}</p><p id="delete-description">This removes the recording and transcript from your workspace. This can’t be undone.</p>{active(meeting) && <p className="delete-processing-note">Queued work will be removed. If transcription is already running, it will stop at the next processing checkpoint and its files will be cleaned up.</p>}{error && <p className="error-banner" role="alert">{error}</p>}
    <div className="dialog-actions"><button autoFocus className="secondary" disabled={busy} onClick={close}>Cancel</button><button className="danger-button" disabled={busy} onClick={async()=>{setBusy(true);setError('');try{await confirm();}catch(e){setError((e as Error).message);setBusy(false);}}}>{busy ? <LoaderCircle className="spin" size={16} /> : <Trash2 size={16} />}{busy ? 'Deleting…' : 'Delete meeting'}</button></div>
  </dialog>;
}

function UploadDialog({ projectId, onClose, onUploaded }: { projectId: string; onClose: () => void; onUploaded: (m: Meeting) => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState('');
  const [speakerCount, setSpeakerCount] = useState('');
  const [meetingDate, setMeetingDate] = useState(new Date().toISOString().slice(0, 10));
  const [participants, setParticipants] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState(0);
  const [dragging, setDragging] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => { dialog.current?.showModal(); return () => dialog.current?.close(); }, []);
  function choose(value?: File) {
    if (!value) return;
    if (value.size > 500 * 1024 * 1024) { setError('File exceeds the 500 MB limit.'); return; }
    if (!value.size) { setError('This file is empty. Choose a recording containing speech.'); return; }
    if (!/\.(wav|mp3|m4a|flac|ogg|webm|aac|mp4|txt|srt)$/i.test(value.name)) { setError('Unsupported file type. Choose WAV, MP3, M4A, FLAC, OGG, WebM, AAC, MP4, or a TXT/SRT transcript.'); return; }
    setFile(value); setError(''); if (!title) setTitle(value.name.replace(/\.[^.]+$/, '').slice(0, 120));
  }
  function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!file || busy) return;
    setBusy(true); setError('');
    const data = new FormData(); data.append('file', file); data.append('title', title); data.append('project_id', projectId); data.append('speaker_count', speakerCount); data.append('meeting_date', meetingDate); data.append('participants', participants);
    const xhr = new XMLHttpRequest(); xhr.open('POST', '/api/meetings');
    xhr.setRequestHeader('X-DecisionTrail-Request', '1');
    xhr.upload.onprogress = e => { if (e.lengthComputable) setProgress(Math.round(e.loaded / e.total * 100)); };
    xhr.onload = () => {
      setBusy(false);
      if (xhr.status === 401) { window.dispatchEvent(new Event('auth-expired')); return; }
      let body;
      try { body = JSON.parse(xhr.responseText); } catch { setError('The server returned an unexpected response. Please try again.'); return; }
      if (xhr.status >= 200 && xhr.status < 300) onUploaded(body.meeting || body);
      else setError(typeof body.detail === 'string' ? body.detail : 'Upload failed. Please try again.');
    };
    xhr.onerror = () => { setBusy(false); setError('Could not reach the server. Check your connection and try again.'); };
    xhr.send(data);
  }
  return <dialog ref={dialog} className="upload-dialog" onCancel={e => { e.preventDefault(); if (!busy) onClose(); }}>
    <form onSubmit={submit}><div className="dialog-heading"><div><div className="eyebrow">NEW MEETING</div><h2>Add a conversation</h2></div><button type="button" className="icon-button" aria-label="Close upload" disabled={busy} onClick={onClose}><X size={21} /></button></div><p className="dialog-description">Upload a recording to create your local transcript.</p>
      <label className="field-label" htmlFor="meeting-title">Meeting title</label><input id="meeting-title" className="text-input" placeholder="e.g. Weekly project check-in" maxLength={120} value={title} disabled={busy} onChange={e => setTitle(e.target.value)} />
      <label className="field-label" htmlFor="meeting-speaker-count">Number of speakers <span className="field-optional">optional</span></label><input id="meeting-speaker-count" className="text-input speaker-count-input" type="number" inputMode="numeric" min={1} max={20} step={1} placeholder="Detect automatically" value={speakerCount} disabled={busy} onChange={e => setSpeakerCount(e.target.value)} /><p className="field-help">If you know how many people spoke, speaker identification is usually more accurate.</p>
      <div className="form-two"><div><label className="field-label" htmlFor="meeting-date">Meeting date</label><input id="meeting-date" className="text-input" type="date" required value={meetingDate} disabled={busy} onChange={e => setMeetingDate(e.target.value)} /></div>
        <div><label className="field-label" htmlFor="meeting-participants">Participants <span className="field-optional">optional</span></label><input id="meeting-participants" className="text-input" placeholder="e.g. Sara, Ahmed, Omar" maxLength={1000} value={participants} disabled={busy} onChange={e => setParticipants(e.target.value)} /></div></div>
      <p className="field-help">Relative deadlines such as “next Friday” are resolved from the meeting date. Participant names help match owners.</p>
      <input ref={input} type="file" className="sr-only" accept=".wav,.mp3,.m4a,.flac,.ogg,.webm,.aac,.mp4,.txt,.srt" aria-label="Audio file" disabled={busy} onChange={e => choose(e.target.files?.[0])} />
      <button type="button" disabled={busy} className={`dropzone ${dragging ? 'dragging' : ''}`} onClick={() => input.current?.click()} onDragOver={e => { e.preventDefault(); if (!busy) setDragging(true); }} onDragLeave={() => setDragging(false)} onDrop={e => { e.preventDefault(); setDragging(false); if (!busy) choose(e.dataTransfer.files[0]); }}>
        <span className="upload-icon">{file ? <FileAudio size={26} /> : <Upload size={26} />}</span><strong>{file ? file.name : 'Drop your recording here'}</strong><span>{file ? `${(file.size / 1024 / 1024).toFixed(1)} MB · Click to choose another file` : 'or click to browse files'}</span><small>Up to 500 MB · English audio, or a TXT/SRT transcript</small>
      </button>
      {error && <div role="alert" className="error-banner">{error}</div>}
      {busy && <div className="upload-progress" role="status"><span>{progress === 100 ? 'Saving recording…' : `Uploading… ${progress}%`}</span><progress max={100} value={progress} /></div>}
      <div className="privacy-line"><ShieldCheck size={16} />Your audio stays on this machine.</div><div className="dialog-actions"><button type="button" className="secondary" disabled={busy} onClick={onClose}>Cancel</button><button type="submit" className="primary" disabled={!file || busy}>{busy ? <LoaderCircle className="spin" size={17} /> : <AudioLines size={17} />}{busy ? 'Uploading…' : 'Create transcript'}</button></div>
    </form>
  </dialog>;
}

function TranscriptImportDialog({ projectId, onClose, onImported }: { projectId: string; onClose: () => void; onImported: (meeting: Meeting) => void }) {
  const [title, setTitle] = useState('');
  const [filename, setFilename] = useState('');
  const [content, setContent] = useState('');
  const [meetingDate, setMeetingDate] = useState(new Date().toISOString().slice(0, 10));
  const [participants, setParticipants] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => { dialog.current?.showModal(); return () => dialog.current?.close(); }, []);

  async function chooseFile(file?: File) {
    if (!file) return;
    if (!/\.(txt|srt)$/i.test(file.name)) { setError('Choose a .txt or .srt transcript.'); return; }
    if (file.size > 10 * 1024 * 1024) { setError('Transcript files must be 10 MB or smaller.'); return; }
    try {
      setContent(await file.text());
      setFilename(file.name);
      if (!title) setTitle(file.name.replace(/\.[^.]+$/, '').slice(0, 120));
      setError('');
    } catch { setError('Could not read this transcript file.'); }
  }

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    if (!content.trim()) { setError('Choose a transcript file or paste transcript text.'); return; }
    setBusy(true); setError('');
    const uploadName = filename || `${title.trim() || 'transcript'}.txt`;
    const data = new FormData();
    data.append('title', title);
    data.append('project_id', projectId);
    data.append('meeting_date', meetingDate);
    data.append('participants', participants);
    data.append('file', new Blob([content], { type: 'text/plain;charset=utf-8' }), uploadName);
    try { onImported(await api<Meeting>('/api/meetings/import', { method: 'POST', body: data })); }
    catch (problem) { setError((problem as Error).message); }
    finally { setBusy(false); }
  }

  return <dialog ref={dialog} className="upload-dialog" onCancel={event => { event.preventDefault(); if (!busy) onClose(); }}>
    <form onSubmit={submit}><div className="dialog-heading"><div><div className="eyebrow">NEW MEETING</div><h2>Import transcript</h2></div><button type="button" className="icon-button" aria-label="Close transcript import" disabled={busy} onClick={onClose}><X size={21} /></button></div>
      <p className="dialog-description">Import a UTF-8 TXT or SRT transcript. This skips speech recognition; decisions are then extracted locally.</p>
      <label className="field-label" htmlFor="transcript-title">Meeting title</label><input id="transcript-title" className="text-input" maxLength={120} required value={title} disabled={busy} onChange={event => setTitle(event.target.value)} />
      <div className="form-two"><div><label className="field-label" htmlFor="transcript-date">Meeting date</label><input id="transcript-date" className="text-input" type="date" required value={meetingDate} disabled={busy} onChange={event => setMeetingDate(event.target.value)} /></div><div><label className="field-label" htmlFor="transcript-participants">Participants <span className="field-optional">optional</span></label><input id="transcript-participants" className="text-input" maxLength={1000} placeholder="e.g. Sara, Ahmed" value={participants} disabled={busy} onChange={event => setParticipants(event.target.value)} /></div></div>
      <label className="field-label" htmlFor="transcript-file">Transcript file</label><input id="transcript-file" className="text-input" type="file" accept=".txt,.srt" disabled={busy} onChange={event => void chooseFile(event.target.files?.[0])} />
      <label className="field-label" htmlFor="transcript-text">Or paste transcript text</label><textarea id="transcript-text" className="text-input transcript-import-text" rows={8} maxLength={10 * 1024 * 1024} value={content} disabled={busy} onChange={event => { setContent(event.target.value); setFilename(''); setError(''); }} />
      <p className="form-explanation">SRT and timestamped TXT retain their supplied times. Plain TXT is imported without timestamps; none are inferred.</p>
      {error && <div role="alert" className="error-banner">{error}</div>}
      {busy && <div className="upload-progress" role="status">Saving transcript…</div>}
      <div className="dialog-actions"><button type="button" className="secondary" disabled={busy} onClick={onClose}>Cancel</button><button type="submit" className="primary" disabled={busy || !content.trim()}>{busy ? <LoaderCircle className="spin" size={17} /> : <FileText size={17} />}{busy ? 'Importing…' : 'Import transcript'}</button></div>
    </form>
  </dialog>;
}

function PipelinePanel({ meeting, access, onChanged }: { meeting: Meeting; access: Access; onChanged: (updated?: Meeting) => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const busyNow = pipelineBusy(meeting);
  async function run() {
    setBusy(true); setError('');
    try { const updated = await api<Meeting>(`/api/meetings/${meeting.id}/extract`, { method: 'POST' }); onChanged(updated); }
    catch (problem) { setError((problem as Error).message); }
    finally { setBusy(false); }
  }
  const summary = meeting.linking_summary;
  return <div className="local-extraction">
    <div><strong>Local decision processing <Help text="The local model extracts decisions with owner, deadline, reason, tasks and dependencies, each linked to its transcript sentence. Then each statement is compared with open decisions from earlier meetings to detect status updates. Nothing leaves this computer." /></strong>
      <p>{busyNow ? `${meeting.pipeline_label}… you can leave this page.`
        : meeting.pipeline === 'awaiting_mapping' ? 'Name the speakers and save the mapping first; extraction starts automatically afterwards.'
        : meeting.pipeline === 'extraction_pending' ? `The local model was unavailable${meeting.pipeline_error ? ` (${meeting.pipeline_error})` : ''}. Processing retries automatically every 15 minutes, or start it again now.`
        : meeting.extracted_at ? `Processed ${date(meeting.extracted_at)} with ${meeting.extraction_model || 'the local model'}${summary ? `: ${summary.decisions ?? 0} decisions, ${summary.tasks ?? 0} tasks, ${summary.dependencies ?? 0} dependencies, ${summary.review_items ?? 0} sent to review` : ''}.`
        : 'Not processed yet.'}</p>
      {busyNow && <progress />}</div>
    {access.manager && !busyNow && <button className="secondary compact" type="button" disabled={busy || meeting.status !== 'completed'} onClick={() => void run()}>{busy ? <LoaderCircle className="spin" size={15} /> : <RefreshCw size={15} />}{meeting.extracted_at ? 'Process again' : 'Extract decisions'}</button>}
    {error && <p className="error-banner extraction-error" role="alert">{error}</p>}
  </div>;
}

function MeetingDecisions({ meeting, access, onChanged }: { meeting: Meeting; access: Access; onChanged: (updated?: Meeting) => void }) {
  const { openDecision, openMeetingAt } = useWorkspace();
  const [records, setRecords] = useState<MeetingDecision[] | null>(null);
  const [decisionText, setDecisionText] = useState('');
  const [evidenceSegmentId, setEvidenceSegmentId] = useState('');
  const [owner, setOwner] = useState<Assignment>({ userId: null, name: '' });
  const [deadline, setDeadline] = useState('');
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const busyNow = pipelineBusy(meeting);

  useEffect(() => {
    let alive = true;
    api<MeetingDecision[]>(`/api/meetings/${meeting.id}/decisions`)
      .then(result => { if (alive) setRecords(result); })
      .catch(problem => { if (alive) setError((problem as Error).message); });
    return () => { alive = false; };
  }, [meeting.id, meeting.pipeline, meeting.extracted_at]);

  async function saveDecision(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true); setError(''); setNotice('');
    try {
      const chosen = assignmentPayload(owner);
      const record = await api<MeetingDecision>(`/api/meetings/${meeting.id}/decisions`, jsonBody('POST', {
        text: decisionText, evidence_segment_id: Number(evidenceSegmentId), owner: chosen.name, owner_user_id: chosen.user_id,
        deadline: deadline || null, reason: reason || null,
      }));
      setRecords(previous => [...(previous || []), record]);
      setDecisionText(''); setEvidenceSegmentId(''); setOwner({ userId: null, name: '' }); setDeadline(''); setReason('');
      setNotice('Decision saved with transcript evidence.'); announce();
    } catch (problem) { setError((problem as Error).message); }
    finally { setBusy(false); }
  }

  if (meeting.status !== 'completed') return <div className="processing-card"><h2>Transcript needed</h2><p>Decisions are extracted once this meeting is transcribed.</p></div>;

  return <div className="detail-grid meeting-decision-grid">
    <section className="transcript-card">
      <div className="transcript-toolbar"><h2>Decisions from this meeting <span>{records?.length ?? 'Loading'}</span></h2></div>
      <PipelinePanel meeting={meeting} access={access} onChanged={onChanged} />
      {records === null ? <div className="loading">Loading decisions…</div> : records.length ? <div className="meeting-decision-list">
        {records.map(record => <article className="meeting-decision-row" key={record.id}>
          <div className="meeting-decision-heading"><h3>{record.text}</h3><StatusPill value={record.status} /></div>
          <p className="meeting-decision-meta">{record.owner || 'Unassigned'}{record.deadline ? ` · Due ${day(record.deadline)}` : ''} · {record.source === 'extracted' ? `Extracted${record.extraction_model ? ` by ${record.extraction_model}` : ''}` : record.source === 'review' ? 'Confirmed in review' : 'Manual'} {record.needs_reassignment ? <ReassignmentFlag /> : null}</p>
          <div className="extraction-flags">{record.deadline_unclear ? <span className="flag-chip" title={record.deadline_text || ''}>Deadline not clear{record.deadline_text ? `: “${record.deadline_text}”` : ''}</span> : null}{record.owner_flag === 'low_confidence' && <span className="flag-chip">Owner suggested by the model; awaiting review</span>}{record.owner_flag === 'unmatched' && <span className="flag-chip">Owner is not a participant or member</span>}{record.owner_flag === 'vague' && <span className="flag-chip">No clear owner stated</span>}</div>
          {record.reason && <p className="meeting-decision-reason">{record.reason}</p>}
          <blockquote className="meeting-decision-evidence">“{record.evidence_text}”</blockquote>
          <div className="meeting-task-actions"><button className="text-action" onClick={() => openMeetingAt(meeting.id, record.evidence_start)}>Evidence at {time(record.evidence_start)}</button><button className="text-action" onClick={() => openDecision(record.id)}>Open decision record<ArrowUpRight size={13} /></button></div>
          <details className="decision-history"><summary>History</summary><DecisionHistory decisionId={record.id} /></details>
        </article>)}
      </div> : <div className="empty-state meeting-decision-empty"><h3>{busyNow ? 'Processing…' : 'No decisions recorded'}</h3><p>{busyNow ? 'Decisions appear here when the local model finishes.' : meeting.extracted_at ? 'The local model found no explicit decision in this transcript.' : 'Run extraction, or add a decision by hand.'}</p></div>}
    </section>
    <aside className="recording-info meeting-decision-form-wrap">
      <h3>Record a decision</h3>
      {!access.manager ? <p className="form-explanation">Only Project Managers record decisions and run extraction. You can view decisions and add tasks.</p> : <>
      <p>Use this for a decision the model missed. Link it to the sentence that supports it.</p>
      <form className="preview-form meeting-decision-form" onSubmit={saveDecision}>
        <label>Decision text<textarea aria-label="Decision text" rows={3} maxLength={500} required value={decisionText} onChange={event => setDecisionText(event.target.value)} /></label>
        <label>Evidence sentence<select aria-label="Evidence segment" required value={evidenceSegmentId} onChange={event => setEvidenceSegmentId(event.target.value)}>
          <option value="" disabled>Choose a transcript sentence</option>
          {(meeting.segments || []).map(segment => <option key={segment.id} value={segment.id}>{segment.start !== null ? `[${time(segment.start)}] ` : ''}{segment.text.slice(0, 140)}</option>)}
        </select></label>
        <AssigneeField label="Decision owner" members={access.members} value={owner} onChange={setOwner} />
        <label>Deadline<input aria-label="Decision deadline" type="date" value={deadline} onChange={event => setDeadline(event.target.value)} /></label>
        <label>Reason<textarea aria-label="Decision reason" rows={2} maxLength={1000} value={reason} onChange={event => setReason(event.target.value)} /></label>
        {error && <p className="error-banner" role="alert">{error}</p>}
        {notice && <p className="success-notice" role="status">{notice}</p>}
        <button className="primary" disabled={busy || !meeting.segments?.length}>{busy ? <LoaderCircle className="spin" size={16} /> : <Plus size={16} />}{busy ? 'Saving…' : 'Save decision'}</button>
      </form></>}
      {!access.manager && error && <p className="error-banner" role="alert">{error}</p>}
    </aside>
  </div>;
}

type ProjectHistoryEvidence = { id: string; text: string; status: string; history: { id: string; meeting_id: string | null; previous_status: string | null; new_status: string | null; quote: string | null; evidence_start: number | null; reason: string | null; confidence: number | null; created_at: string; change_type: string }[] };

function CrossMeetingUpdates({ meeting }: { meeting: Meeting }) {
  const { openDecision, openMeetingAt, navigate } = useWorkspace();
  const [updates, setUpdates] = useState<{ decision: ProjectHistoryEvidence; row: ProjectHistoryEvidence['history'][number] }[] | null>(null);
  const [reviews, setReviews] = useState<{ id: string; review_type: string; decision_text: string | null; task_title: string | null; statement: string | null; suggested_status: string | null }[]>([]);
  const summary = meeting.linking_summary?.linking;
  useEffect(() => {
    let alive = true;
    (async () => {
      const decisions = await api<{ id: string; text: string; status: string; meeting_id: string }[]>(`/api/projects/${meeting.project_id}/decisions`);
      const earlier = decisions.filter(item => item.meeting_id !== meeting.id);
      const details = await Promise.all(earlier.map(item => api<{ history: ProjectHistoryEvidence['history'] }>(`/api/decisions/${item.id}/history`).then(result => ({ ...item, history: result.history }))));
      const rows = details.flatMap(decision => decision.history.filter(row => row.meeting_id === meeting.id && row.change_type !== 'created').map(row => ({ decision, row })));
      const open = await api<typeof reviews>(`/api/projects/${meeting.project_id}/review?status=open`);
      if (alive) { setUpdates(rows); setReviews(open.filter(item => (item as unknown as { meeting_id: string }).meeting_id === meeting.id)); }
    })().catch(() => { if (alive) setUpdates([]); });
    return () => { alive = false; };
  }, [meeting.id, meeting.pipeline]);
  if (meeting.status !== 'completed') return <div className="processing-card"><h2>Transcript needed</h2><p>Statements are compared with earlier decisions after transcription and extraction.</p></div>;
  return <section className="panel padded-panel">
    <div className="heading-title"><h2>Cross-meeting updates</h2><Help text="Each statement in this meeting is compared with open decisions and tasks from earlier meetings (retrieval), then a local verifier decides whether it reports progress, a risk, a blocker, a postponement, completion, cancellation or a replacement. Confident, permitted changes are applied with this sentence as evidence; the rest go to the review queue." /></div>
    {!summary ? <p className="inline-explanation">{pipelineBusy(meeting) ? 'Linking is running…' : 'Linking has not run for this meeting yet. It runs after decision extraction.'}</p>
      : <div className="linking-summary"><div><strong>{summary.statements ?? 0}</strong><span>Statements checked</span></div><div><strong>{summary.candidates ?? 0}</strong><span>Candidate links</span></div><div><strong>{summary.applied ?? 0}</strong><span>Status changes applied</span></div><div><strong>{summary.task_links ?? 0}</strong><span>Task mentions linked</span></div><div><strong>{summary.review_items ?? 0}</strong><span>Sent to review</span></div></div>}
    {summary && <p className="caption">Retrieval: {summary.retriever || 'TF-IDF'} · Verifier: {summary.verifier || '—'}</p>}
    <h3 className="small-heading">Changes to earlier decisions</h3>
    {updates === null ? <div className="loading"><LoaderCircle className="spin" />Loading…</div> : updates.length ? updates.map(({ decision, row }) => <div className="linked-item" key={row.id}><GitCompareArrows size={19} /><span><button className="text-action" onClick={() => openDecision(decision.id)}><strong>{decision.text}</strong></button><small>{row.previous_status} → {row.new_status}{row.confidence !== null ? ` · confidence ${row.confidence.toFixed(2)}` : ''}{row.reason ? ` · ${row.reason}` : ''}</small>{row.quote && <button className="text-action" onClick={() => openMeetingAt(meeting.id, row.evidence_start)}>“{row.quote}” · {time(row.evidence_start)}</button>}</span>{row.new_status && <StatusPill value={row.new_status} />}</div>) : <p className="caption">No earlier decision changed because of this meeting.</p>}
    {reviews.length > 0 && <><h3 className="small-heading">Waiting for review</h3>{reviews.map(item => <div className="linked-item" key={item.id}><ShieldCheck size={19} /><span><strong>{item.decision_text || item.task_title}</strong><small>{item.statement}{item.suggested_status ? ` · suggested ${item.suggested_status}` : ''}</small></span></div>)}<button className="secondary" onClick={() => navigate('review')}>Open review queue<ChevronRight size={15} /></button></>}
  </section>;
}

const UNLABELLED = '__unlabelled';
const speakerName = (speakers: MeetingSpeaker[], id: string | null | undefined) => {
  if (!id) return null;
  return speakers.find(speaker => speaker.speaker_id === id)?.name || id;
};
const speakerTone = (speakers: MeetingSpeaker[], id: string | null | undefined) => {
  const index = speakers.findIndex(speaker => speaker.speaker_id === id);
  return index < 0 ? 'speaker-tone-none' : `speaker-tone-${index % 6}`;
};
const clipSeconds = (start: number | null, end: number | null) => start === null || end === null ? 5 : Math.min(10, Math.max(5, end - start));

function SpeakerJobPanel({ meeting, canMap, hasLabels, onChanged }: { meeting: Meeting; canMap: boolean; hasLabels: boolean; onChanged: (updated?: Meeting) => void }) {
  const [count, setCount] = useState(meeting.speaker_count ? String(meeting.speaker_count) : '');
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  if (meeting.source_type !== 'audio') return null;
  const running = identifying(meeting);
  async function identify() {
    if (hasLabels && !confirming) { setConfirming(true); return; }
    setBusy(true); setError('');
    try {
      const updated = await api<Meeting>(`/api/meetings/${meeting.id}/speakers/identify`, jsonBody('POST', { speaker_count: count.trim() ? Number(count) : null }));
      setConfirming(false); onChanged(updated);
    } catch (problem) { setError((problem as Error).message); }
    finally { setBusy(false); }
  }
  if (running) return <div className="speaker-job" role="status"><LoaderCircle className="spin" size={18} /><div><strong>{meeting.speaker_job === 'queued' ? 'Waiting to identify speakers' : 'Identifying speakers locally'}</strong><p>The transcript stays available. Speaker labels and names on this page are replaced when this finishes.</p><progress max={100} value={meeting.speaker_progress || 0} /></div></div>;
  return <div className="speaker-job idle">
    {meeting.speaker_job === 'failed' && <p className="error-banner" role="alert">{meeting.speaker_error || 'Speaker identification could not finish.'}</p>}
    {!meeting.diarization_available ? <p className="form-explanation">Automatic speaker identification is not set up on this computer. You can still label utterances by hand below. To set it up, run <code>scripts\download_diarization_model.py</code> and restart DecisionTrail.</p>
      : !canMap ? <p className="form-explanation">{meeting.diarized_at ? 'Speakers were identified locally from the recording.' : 'Speakers have not been identified for this recording.'} The uploader or a Project Manager can run identification again.</p>
      : <div className="speaker-identify">
        <div><strong>{meeting.diarized_at ? 'Identify speakers again' : 'Identify speakers'}</strong><p>{meeting.diarized_at ? `Last run ${date(meeting.diarized_at)} on this computer.` : 'Runs locally on this computer from the recording.'} Giving the number of people who spoke usually improves the result.</p></div>
        <label className="field-label" htmlFor="speaker-identify-count">Number of speakers</label>
        <input id="speaker-identify-count" className="text-input speaker-count-input" type="number" min={1} max={20} step={1} placeholder="Automatic" value={count} disabled={busy} onChange={event => { setCount(event.target.value); setConfirming(false); }} />
        {confirming && <p className="speaker-warning" role="alert">This replaces the current labels, names and corrections for this meeting. Text and timestamps are kept.</p>}
        <button type="button" className={confirming ? 'danger-button' : 'secondary'} disabled={busy} onClick={() => void identify()}>{busy ? <LoaderCircle className="spin" size={15} /> : <RefreshCw size={15} />}{confirming ? 'Replace speaker labels' : meeting.diarized_at || meeting.speaker_job === 'failed' ? 'Run again' : 'Identify speakers'}</button>
        {confirming && <button type="button" className="text-action" onClick={() => setConfirming(false)}>Cancel</button>}
      </div>}
    {error && <p className="error-banner" role="alert">{error}</p>}
  </div>;
}

function MeetingSpeakers({ meeting, access, speakers, setSpeakers, onChanged }: { meeting: Meeting; access: Access; speakers: MeetingSpeaker[] | null; setSpeakers: (value: MeetingSpeaker[]) => void; onChanged: (updated?: Meeting) => void }) {
  const [selectedId, setSelectedId] = useState('');
  const [name, setName] = useState<Assignment>({ userId: null, name: '' });
  const canMap = access.manager || access.uploader;
  const [mergeTarget, setMergeTarget] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const audio = useRef<HTMLAudioElement>(null);
  const stopTimer = useRef<number | null>(null);
  const segments = meeting.segments || [];
  const unlabelled = segments.filter(segment => !segment.speaker_id);
  const running = identifying(meeting);
  const editable = canMap && !running;

  useEffect(() => () => { if (stopTimer.current !== null) window.clearTimeout(stopTimer.current); }, []);
  useEffect(() => {
    if (!speakers) return;
    const valid = speakers.some(speaker => speaker.speaker_id === selectedId) || (selectedId === UNLABELLED && unlabelled.length > 0);
    if (!valid) setSelectedId(speakers[0]?.speaker_id || (unlabelled.length ? UNLABELLED : ''));
  }, [speakers, unlabelled.length, selectedId]);

  const selected = speakers?.find(speaker => speaker.speaker_id === selectedId) || null;
  useEffect(() => { setName(assignmentOf(selected?.member_user_id || null, selected?.name || null)); setMergeTarget(''); }, [selectedId, selected?.name, selected?.member_user_id]);
  const utterances = selectedId === UNLABELLED ? unlabelled : segments.filter(segment => segment.speaker_id === selectedId);

  async function run(action: () => Promise<void>) {
    setBusy(true); setError(''); setNotice('');
    try { await action(); } catch (problem) { setError((problem as Error).message); } finally { setBusy(false); }
  }
  const saveName = () => run(async () => {
    if (!selected) return;
    const updated = await api<MeetingSpeaker>(`/api/meetings/${meeting.id}/speakers/${encodeURIComponent(selected.speaker_id)}`,
      jsonBody('PATCH', name.userId ? { member_user_id: name.userId } : { name: name.name.trim() || null }));
    setSpeakers((speakers || []).map(speaker => speaker.speaker_id === updated.speaker_id ? updated : speaker));
    setNotice(updated.name ? `${selected.speaker_id} is now shown as ${updated.name}.` : 'Speaker name cleared.');
  });
  const [unknown, setUnknown] = useState<string[]>([]);
  const saveMapping = () => run(async () => {
    const updated = await api<Meeting>(`/api/meetings/${meeting.id}/speakers/confirm`, jsonBody('POST', { unknown_ids: unknown }));
    onChanged(updated);
    setNotice('Speaker mapping saved. Decision extraction has started.');
  });
  const unnamed = (speakers || []).filter(speaker => !speaker.name && !unknown.includes(speaker.speaker_id));
  const mergeLabels = () => run(async () => {
    if (!selected || !mergeTarget) return;
    const updated = await api<MeetingSpeaker[]>(`/api/meetings/${meeting.id}/speakers/merge`, jsonBody('POST', { source_id: selected.speaker_id, target_id: mergeTarget }));
    setSpeakers(updated); setSelectedId(mergeTarget); onChanged();
    setNotice('Speaker labels merged. Transcript timestamps and utterance IDs were preserved.');
  });
  const moveUtterance = (segment: Segment, target: string) => run(async () => {
    const result = await api<{ speaker_id: string | null; speakers: MeetingSpeaker[] }>(`/api/meetings/${meeting.id}/segments/${segment.id}/speaker`,
      jsonBody('PATCH', { speaker_id: target === UNLABELLED ? null : target }));
    setSpeakers(result.speakers); onChanged();
    setNotice(result.speaker_id ? `Utterance at ${time(segment.start)} moved to ${speakerName(result.speakers, result.speaker_id)}.` : `Utterance at ${time(segment.start)} no longer has a speaker.`);
  });

  async function play(start: number | null, end: number | null) {
    if (start === null || !audio.current) return;
    if (stopTimer.current !== null) window.clearTimeout(stopTimer.current);
    audio.current.currentTime = start;
    try {
      await audio.current.play();
      stopTimer.current = window.setTimeout(() => audio.current?.pause(), clipSeconds(start, end) * 1000);
      setError('');
    } catch { setError('The audio clip could not be played. Use the transcript tab to check recording access.'); }
  }

  if (meeting.status !== 'completed') return <div className="processing-card"><h2>Transcript needed</h2><p>Speakers can be identified and named after the transcript is ready.</p></div>;
  const hasAudio = meeting.source_type === 'audio';
  const labelOptions = (current: string | null | undefined) => <>
    {(speakers || []).filter(speaker => speaker.speaker_id !== current).map(speaker => <option key={speaker.speaker_id} value={speaker.speaker_id}>{speaker.name ? `${speaker.name} (${speaker.speaker_id})` : speaker.speaker_id}</option>)}
    <option value="new">New speaker</option>
    {current && <option value={UNLABELLED}>No speaker</option>}
  </>;

  return <div className="speaker-workspace">
    <div className="local-extraction speaker-status"><div><strong>Speaker mapping</strong><p>Speakers are found as anonymous labels (SPEAKER_00, SPEAKER_01…). A person listens to the clips and says who each label is. DecisionTrail does not recognise voices or use voice biometrics.</p></div><span className="local-only-tag">LOCAL AUDIO</span></div>
    {canMap && (speakers || []).length > 0 && <div className={`local-extraction mapping-save${meeting.pipeline === 'awaiting_mapping' ? ' needs-mapping' : ''}`}>
      <div><strong>{meeting.mapping_saved_at ? `Mapping saved ${date(meeting.mapping_saved_at)}` : 'Save the speaker mapping'} <Help text="Every label needs a name, a project member, or Unknown. Saving starts local decision extraction for this meeting." /></strong>
        <p>{unnamed.length ? `Still unnamed: ${unnamed.map(speaker => speaker.speaker_id).join(', ')}. Name them below, or mark them Unknown.` : 'Every label is named or marked Unknown.'}</p>
        {(speakers || []).filter(speaker => !speaker.name).length > 0 && <div className="extraction-flags">{(speakers || []).filter(speaker => !speaker.name).map(speaker => <label key={speaker.speaker_id} className="checkbox-label"><input type="checkbox" checked={unknown.includes(speaker.speaker_id)} onChange={event => setUnknown(event.target.checked ? [...unknown, speaker.speaker_id] : unknown.filter(id => id !== speaker.speaker_id))} />{speaker.speaker_id} is Unknown</label>)}</div>}</div>
      <button type="button" className="primary" disabled={busy || unnamed.length > 0 || running || pipelineBusy(meeting)} onClick={() => void saveMapping()}><Check size={15} />Save mapping</button>
    </div>}
    <SpeakerJobPanel key={`${meeting.id}-${meeting.speaker_job}-${meeting.diarized_at}`} meeting={meeting} canMap={canMap} hasLabels={(speakers || []).length > 0} onChanged={onChanged} />
    {error && <p className="error-banner" role="alert">{error}</p>}{notice && <p className="success-notice" role="status">{notice}</p>}
    {hasAudio && <audio ref={audio} preload="metadata" src={`/api/meetings/${meeting.id}/audio`} className="speaker-audio" />}
    {speakers === null ? <div className="loading">Loading speaker labels…</div> : segments.length === 0 ? <div className="empty-state meeting-decision-empty"><Mic2 size={24} /><h3>No utterances</h3><p>This transcript has no speech to label.</p></div> : <>
      {speakers.length === 0 && <div className="empty-state meeting-decision-empty speaker-empty"><Mic2 size={24} /><h3>No speaker labels yet</h3><p>{hasAudio && meeting.diarization_available ? 'Identify speakers above, or label utterances by hand below.' : 'Label utterances by hand below: choose “New speaker” for the first utterance of each person, then name the labels.'}</p></div>}
      <div className="speaker-mapping-grid">
        <section className="transcript-card speaker-label-list"><div className="transcript-toolbar"><h2>Speaker labels <span>{speakers.length}</span></h2></div>
          {speakers.map(speaker => <button className={`speaker-label-row${selectedId === speaker.speaker_id ? ' active' : ''}`} key={speaker.speaker_id} onClick={() => setSelectedId(speaker.speaker_id)}><span className={`avatar speaker-dot ${speakerTone(speakers, speaker.speaker_id)}`}>{speaker.speaker_id.replace('SPEAKER_', '')}</span><span><strong>{speaker.name || speaker.speaker_id}</strong><small>{speaker.name ? `${speaker.speaker_id}${speaker.member_user_id ? ' · Project member' : ''} · ` : 'Name not assigned · '}{speaker.utterances} {speaker.utterances === 1 ? 'utterance' : 'utterances'}{speaker.talk_seconds ? ` · ${time(speaker.talk_seconds)} speaking` : ''}</small></span><ChevronRight size={16} /></button>)}
          {unlabelled.length > 0 && <button className={`speaker-label-row${selectedId === UNLABELLED ? ' active' : ''}`} onClick={() => setSelectedId(UNLABELLED)}><span className="avatar speaker-dot speaker-tone-none">?</span><span><strong>No speaker</strong><small>{unlabelled.length} {unlabelled.length === 1 ? 'utterance' : 'utterances'} without a label</small></span><ChevronRight size={16} /></button>}
        </section>
        {selected ? <section className="recording-info speaker-editor"><span className="eyebrow">{selected.speaker_id} · LISTEN AND NAME</span>
          <div className="speaker-samples">{selected.samples.map(sample => <div className="speaker-sample" key={sample.segment_id}>
            <blockquote className="meeting-decision-evidence">“{sample.text}”</blockquote>
            <div className="speaker-sample-meta"><small>{sample.start === null ? 'No audio timestamp' : `${time(sample.start)} · ${Math.round(clipSeconds(sample.start, sample.end))}-second clip`}</small>{hasAudio && sample.start !== null && <button type="button" className="secondary compact speaker-play" aria-label={`Play clip at ${time(sample.start)}`} onClick={() => void play(sample.start, sample.end)}><Headphones size={15} />Play clip</button>}</div>
          </div>)}</div>
          {!canMap ? <p className="form-explanation">Only the uploader or a Project Manager can map speakers for this meeting.</p> : <>
            <div className="preview-form speaker-assignee"><AssigneeField label="Speaker is" members={access.members} value={name} onChange={setName} suggestions={meeting.participants || []} /></div>
            <button type="button" className="primary" disabled={busy || !editable} onClick={() => void saveName()}><Check size={15} />Save name</button>
          </>}
          {editable && speakers.length > 1 && <div className="speaker-merge"><label className="field-label" htmlFor="speaker-merge-target">Same person as another label? Merge into</label><select id="speaker-merge-target" className="text-input" value={mergeTarget} onChange={event => setMergeTarget(event.target.value)}><option value="">Choose a speaker</option>{speakers.filter(speaker => speaker.speaker_id !== selected.speaker_id).map(speaker => <option key={speaker.speaker_id} value={speaker.speaker_id}>{speaker.speaker_id}{speaker.name ? ` · ${speaker.name}` : ''}</option>)}</select><button type="button" className="secondary" disabled={busy || !mergeTarget} onClick={() => void mergeLabels()}><GitCompareArrows size={15} />Merge labels</button></div>}
        </section> : selectedId === UNLABELLED ? <section className="recording-info speaker-editor"><h3 className="speaker-editor-title">Utterances without a speaker</h3><p className="form-explanation">These utterances have no speaker label{hasAudio && meeting.diarized_at ? ', usually because nobody was clearly speaking at that moment' : ''}. Assign each one in the list below, or choose “New speaker”.</p></section> : null}
      </div>
      {selectedId && <section className="transcript-card speaker-utterances"><div className="transcript-toolbar"><h2>{selectedId === UNLABELLED ? 'Utterances without a speaker' : `Utterances by ${selected?.name || selectedId}`} <span>{utterances.length}</span></h2></div>
        <p className="speaker-utterances-help">{editable ? 'If an utterance was given to the wrong person, move it. Text and timestamps never change.' : 'Speaker corrections are made by the uploader or a Project Manager.'}</p>
        <div className="speaker-utterance-list">{utterances.map(segment => <div className="speaker-utterance" key={segment.id}>
          {hasAudio && segment.start !== null ? <button type="button" className="timestamp" aria-label={`Play utterance at ${time(segment.start)}`} onClick={() => void play(segment.start, segment.end)}>{time(segment.start)}</button> : <span className="timestamp">{segment.start === null ? '—' : time(segment.start)}</span>}
          <p>{segment.text}</p>
          {editable && <select aria-label={`Move utterance at ${time(segment.start)} to`} className="text-input speaker-move" value="" disabled={busy} onChange={event => { if (event.target.value) void moveUtterance(segment, event.target.value); }}><option value="">{segment.speaker_id ? 'Move to…' : 'Assign to…'}</option>{labelOptions(segment.speaker_id)}</select>}
        </div>)}</div>
      </section>}
    </>}
  </div>;
}

function MeetingTasks({ meeting, access }: { meeting: Meeting; access: Access }) {
  const [records, setRecords] = useState<MeetingTask[] | null>(null);
  const [decisions, setDecisions] = useState<MeetingDecision[]>([]);
  const [editingId, setEditingId] = useState('');
  const [deletingId, setDeletingId] = useState('');
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [assignee, setAssignee] = useState<Assignment>({ userId: null, name: '' });
  const [dueDate, setDueDate] = useState('');
  const [status, setStatus] = useState<MeetingTask['status']>('To Do');
  const [decisionId, setDecisionId] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  useEffect(() => {
    let alive = true;
    setRecords(null);
    Promise.all([
      api<MeetingTask[]>(`/api/meetings/${meeting.id}/tasks`),
      api<MeetingDecision[]>(`/api/meetings/${meeting.id}/decisions`),
    ]).then(([taskRecords, decisionRecords]) => {
      if (alive) { setRecords(taskRecords); setDecisions(decisionRecords); }
    }).catch(problem => {
      if (alive) { setRecords([]); setError((problem as Error).message); }
    });
    return () => { alive = false; };
  }, [meeting.id]);

  function resetForm() {
    setEditingId(''); setTitle(''); setDescription(''); setAssignee({ userId: null, name: '' });
    setDueDate(''); setStatus('To Do'); setDecisionId('');
  }

  function editTask(task: MeetingTask) {
    setEditingId(task.id); setTitle(task.title); setDescription(task.description);
    setAssignee(assignmentOf(task.assignee_user_id, task.assignee)); setDueDate(task.due_date || '');
    setStatus(task.status); setDecisionId(task.decision_id || '');
    setError(''); setNotice('');
  }

  async function saveTask(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true); setError(''); setNotice('');
    const chosen = assignmentPayload(assignee);
    const payload = {
      title, description, assignee: chosen.name, assignee_user_id: chosen.user_id,
      due_date: dueDate || null, status, decision_id: decisionId || null,
    };
    try {
      if (editingId) {
        const updated = await api<MeetingTask>(`/api/tasks/${editingId}`, {
          method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload),
        });
        setRecords(previous => (previous || []).map(task => task.id === updated.id ? updated : task));
        setNotice('Task updated.');
      } else {
        const created = await api<MeetingTask>(`/api/meetings/${meeting.id}/tasks`, {
          method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload),
        });
        setRecords(previous => [...(previous || []), created]);
        setNotice('Task saved.');
      }
      resetForm();
    } catch (problem) { setError((problem as Error).message); }
    finally { setBusy(false); }
  }

  async function deleteTask(taskId: string) {
    setBusy(true); setError(''); setNotice('');
    try {
      await api<void>(`/api/tasks/${taskId}`, { method: 'DELETE' });
      setRecords(previous => (previous || []).filter(task => task.id !== taskId));
      setDeletingId('');
      setNotice('Task deleted.');
    } catch (problem) { setError((problem as Error).message); }
    finally { setBusy(false); }
  }

  if (meeting.status !== 'completed') return <div className="processing-card"><h2>Transcript needed</h2><p>Once this meeting is transcribed, you can add tasks and link them to its decisions.</p></div>;

  return <div className="detail-grid meeting-decision-grid">
    <section className="transcript-card">
      <div className="transcript-toolbar"><h2>Meeting tasks <span>{records?.length ?? 'Loading'}</span></h2></div>
      {records === null ? <div className="loading">Loading tasks…</div> : records.length ? <div className="meeting-decision-list">
        {records.map(task => <article className="meeting-task-row" key={task.id}>
          <div className="meeting-decision-heading"><h3>{task.title}</h3><span>{task.status}</span></div>
          <p className="meeting-decision-meta">{task.assignee || 'Unassigned'}{task.assignee_user_id === access.userId ? ' (you)' : !task.assignee_user_id && task.assignee && task.assignee !== 'Unassigned' ? ' (outside project)' : ''}{task.due_date ? ` · Due ${day(task.due_date)}` : ''} · {task.source} {task.needs_reassignment ? <ReassignmentFlag /> : null}</p>
          {task.description && <p className="meeting-decision-reason">{task.description}</p>}
          {task.decision_id && <small>Decision: {decisions.find(decision => decision.id === task.decision_id)?.text || 'Linked decision'}</small>}
          <div className="meeting-task-actions">
            {(access.manager || task.assignee_user_id === access.userId) && <button className="text-action" onClick={() => editTask(task)}>Edit</button>}
            {!access.manager ? null : deletingId === task.id ? <><span>Delete this task?</span><button className="text-action danger-text" disabled={busy} onClick={() => deleteTask(task.id)}>Confirm</button><button className="text-action" onClick={() => setDeletingId('')}>Cancel</button></> : <button className="text-action danger-text" disabled={busy} onClick={() => setDeletingId(task.id)}>Delete</button>}
          </div>
        </article>)}
      </div> : <div className="empty-state meeting-decision-empty"><h3>No tasks recorded</h3><p>Add a manual task and optionally link it to a decision from this meeting.</p></div>}
    </section>
    <aside className="recording-info meeting-decision-form-wrap">
      <h3>{editingId ? 'Edit task' : 'Record a task'}</h3>
      <p>Assign a project member, or type the name of someone outside the project. {access.manager ? 'As a Project Manager you can edit or delete any task.' : 'Team Members can edit tasks assigned to them.'}</p>
      <form className="preview-form meeting-decision-form" onSubmit={saveTask}>
        <label>Task title<input aria-label="Task title" maxLength={200} required value={title} onChange={event => setTitle(event.target.value)} /></label>
        <label>Description<textarea aria-label="Task description" rows={3} maxLength={2000} value={description} onChange={event => setDescription(event.target.value)} /></label>
        <AssigneeField label="Task assignee" members={access.members} value={assignee} onChange={setAssignee} />
        <label>Due date<input aria-label="Task due date" type="date" value={dueDate} onChange={event => setDueDate(event.target.value)} /></label>
        <label>Status<select aria-label="Task status" value={status} onChange={event => setStatus(event.target.value as MeetingTask['status'])}>{['To Do','In Progress','Blocked','Completed','Cancelled'].map(value => <option key={value}>{value}</option>)}</select></label>
        <label>Parent decision<select aria-label="Parent decision" value={decisionId} onChange={event => setDecisionId(event.target.value)}><option value="">No linked decision</option>{decisions.map(decision => <option key={decision.id} value={decision.id}>{decision.text}</option>)}</select></label>
        {error && <p className="error-banner" role="alert">{error}</p>}
        {notice && <p className="success-notice" role="status">{notice}</p>}
        <div className="meeting-task-form-actions"><button className="primary" disabled={busy || !records}>{busy ? <LoaderCircle className="spin" size={16} /> : <Plus size={16} />}{busy ? 'Saving…' : editingId ? 'Save changes' : 'Save task'}</button>{editingId && <button type="button" className="secondary" onClick={resetForm}>Cancel edit</button>}</div>
      </form>
    </aside>
  </div>;
}

type Access = { userId: string; manager: boolean; uploader: boolean; members: Member[] };

function MeetingDetail({ meeting: m, userId, jumpTo, onBack, onRetry, onDelete, onChanged }: { meeting: Meeting; userId: string; jumpTo?: number; onBack: () => void; onRetry: () => void; onDelete: () => void; onChanged: (updated?: Meeting) => void }) {
  const [tab, setTab] = useViewState(`meeting.${m.id}.tab`, 'Transcript');
  const [members, setMembers] = useState<Member[]>([]);
  const [speakers, setSpeakers] = useState<MeetingSpeaker[] | null>(null);
  const [speakerError, setSpeakerError] = useState('');
  useEffect(() => {
    let alive = true;
    api<Member[]>(`/api/projects/${m.project_id}/members`).then(result => { if (alive) setMembers(result); }).catch(() => { if (alive) setMembers([]); });
    return () => { alive = false; };
  }, [m.project_id]);
  // Labels change when the worker finishes identifying speakers; reload names then.
  useEffect(() => {
    if (m.status !== 'completed') return;
    let alive = true;
    api<MeetingSpeaker[]>(`/api/meetings/${m.id}/speakers`)
      .then(result => { if (alive) { setSpeakers(result); setSpeakerError(''); } })
      .catch(problem => { if (alive) { setSpeakers([]); setSpeakerError((problem as Error).message); } });
    return () => { alive = false; };
  }, [m.id, m.status, m.diarized_at, m.speaker_job]);
  const access: Access = { userId, manager: m.viewer_role === 'manager', uploader: m.owner_id === userId, members };
  const player = useRef<HTMLAudioElement>(null);
  const [query, setQuery] = useState('');
  const [position, setPosition] = useState(0);
  const [playError, setPlayError] = useState('');
  const segments = m.segments || [];
  const canExportSrt = segments.every(segment => segment.start !== null && segment.end !== null && segment.end > segment.start);
  const [jumpSegment, setJumpSegment] = useState<number | null>(null);
  useEffect(() => {
    if (jumpTo === undefined || m.status !== 'completed') return;
    setTab('Transcript');
    const target = segments.find(segment => segment.start !== null && segment.end !== null && jumpTo >= segment.start - 0.5 && jumpTo < segment.end) || segments.find(segment => segment.start !== null && segment.start >= jumpTo);
    if (target) {
      setJumpSegment(target.id);
      window.setTimeout(() => document.getElementById(`segment-${target.id}`)?.scrollIntoView({ block: 'center' }), 100);
      if (player.current && m.source_type === 'audio') player.current.currentTime = jumpTo;
    }
  }, [jumpTo, m.status]);
  async function seek(seconds: number) {
    if (!player.current) return;
    player.current.currentTime = seconds;
    try { await player.current.play(); setPlayError(''); } catch { setPlayError('Use the audio player’s play button to listen to this recording.'); }
  }
  return <>
    <button className="back-link" onClick={onBack}><ArrowLeft size={16} />All meetings</button>
    <section className="page-heading detail-heading"><div><div className="eyebrow">MEETING TRANSCRIPT</div><h1>{m.title}</h1><p>{date(m.meeting_date || m.created_at)}{m.participants?.length ? <><span className="dot-separator">·</span>{m.participants.join(', ')}</> : null}<span className="dot-separator">·</span>{m.source_type === 'audio' && m.duration ? `${time(m.duration)} recording` : m.filename}</p></div><div className="heading-actions"><Badge status={m.status} meeting={m} />{access.manager && <button className="secondary delete-button" onClick={onDelete}><Trash2 size={15} />Delete</button>}</div></section>
    <div className="screen-tabs meeting-tabs" role="tablist" aria-label="Meeting sections">{['Transcript','Speakers','Decisions','Tasks','Cross-meeting updates'].map(t => <button role="tab" aria-selected={tab === t} className={tab === t ? 'active' : ''} key={t} onClick={() => setTab(t)}>{t}{t === 'Speakers' && m.pipeline === 'awaiting_mapping' && <span className="tab-preview">Action needed</span>}</button>)}</div>
    {tab !== 'Transcript' ? tab === 'Decisions' ? <MeetingDecisions meeting={m} access={access} onChanged={onChanged} /> : tab === 'Tasks' ? <MeetingTasks meeting={m} access={access} /> : tab === 'Speakers' ? <>{speakerError && <p className="error-banner" role="alert">{speakerError}</p>}<MeetingSpeakers meeting={m} access={access} speakers={speakers} setSpeakers={setSpeakers} onChanged={onChanged} /></> : <CrossMeetingUpdates meeting={m} /> : active(m) ? <div className="processing-card" role="status"><div className="processing-symbol"><AudioLines size={36} /></div><h2>{m.status === 'queued' ? 'Your recording is in the queue' : m.stage}</h2><p>{m.status === 'queued' ? 'Transcription will begin as soon as your recording reaches the front of the queue.' : 'You can leave this page. Your transcript will be saved here.'}</p><progress max={100} value={m.progress} /><small>{m.progress > 0 ? `${Math.round(m.progress)}% of the audio processed` : 'Preparing your transcript…'}</small></div> : m.status === 'failed' ? <div className="processing-card failure"><FileAudio size={35} /><h2>Let’s try that again</h2><p>{m.error}</p>{access.manager || access.uploader ? <button className="primary" onClick={onRetry}><RefreshCw size={17} />Retry transcription</button> : <p className="form-explanation">The uploader or a Project Manager can retry this transcription.</p>}</div> : <div className="detail-grid">
      <section className="transcript-card"><div className="transcript-toolbar"><h2><FileText size={18} />Transcript <span>{segments.length} {segments.length === 1 ? 'segment' : 'segments'}</span></h2><div className="exports"><a className="secondary compact" href={`/api/meetings/${m.id}/export?format=txt`}><ArrowDownToLine size={15} />TXT</a>{canExportSrt && <a className="secondary compact" href={`/api/meetings/${m.id}/export?format=srt`}><ArrowDownToLine size={15} />SRT</a>}</div></div><div className="transcript-search"><Search size={17} /><input aria-label="Search transcript" placeholder="Find something in this conversation…" value={query} onChange={e => setQuery(e.target.value)} /></div>
      <div className="segments">{segments.length ? segments.filter(s => s.text.toLowerCase().includes(query.toLowerCase())).map(s => { const hasTiming = s.start !== null && s.end !== null; return <div key={s.id} id={`segment-${s.id}`} className={`segment ${hasTiming && position >= s.start! && position < s.end! ? 'current' : ''}${jumpSegment === s.id ? ' jump-target' : ''}`}>{hasTiming && m.source_type === 'audio' ? <button className="timestamp" onClick={() => seek(s.start!)} aria-label={`Play from ${time(s.start)}`}>{time(s.start)}</button> : <span className="timestamp" aria-label={hasTiming ? `Timestamp ${time(s.start)}` : 'Timestamp unavailable'}>{hasTiming ? time(s.start) : '—'}</span>}<p>{s.speaker_id && speakers && <span className={`speaker-chip ${speakerTone(speakers, s.speaker_id)}`}>{speakerName(speakers, s.speaker_id)}</span>}{s.text}</p></div>; }) : <div className="no-speech"><Headphones size={28} /><h3>No speech detected</h3><p>Try a recording with clearer speech and less background noise.</p></div>}{segments.length > 0 && !segments.some(s => s.text.toLowerCase().includes(query.toLowerCase())) && <p className="no-results">No transcript segments match your search.</p>}</div>
      {m.source_type === 'audio' ? <div className="player"><span><Headphones size={16} />Listen to the recording</span><audio ref={player} controls preload="metadata" src={`/api/meetings/${m.id}/audio`} onTimeUpdate={() => setPosition(player.current?.currentTime || 0)} onError={() => setPlayError('Audio playback could not load. Refresh the page and try again.')} />{playError && <p role="alert">{playError}</p>}</div> : <div className="player text-source-note"><span><FileText size={16} />Imported transcript</span><p>The original text file is stored locally. No audio is attached.</p></div>}</section>
      <aside className="recording-info"><h3>{m.source_type === 'audio' ? 'Recording details' : 'Transcript details'}</h3><dl><dt>Source file</dt><dd>{m.filename}</dd><dt>Duration</dt><dd>{m.duration === null ? 'Not available' : time(m.duration)}</dd><dt>Language</dt><dd>English</dd><dt>Processing time</dt><dd>{m.source_type === 'audio' ? time(m.processing_seconds || 0) : 'Not applicable'}{m.fallback_device === 'cpu' ? ' (retried on CPU)' : ''}</dd><dt>Pipeline</dt><dd>{m.pipeline_label || '—'}</dd></dl><div className="info-divider" /><div className="verified"><ShieldCheck size={20} /><div><strong>{m.source_type === 'audio' ? 'Processed locally' : 'Stored locally'}</strong><p>{m.source_type === 'audio' ? 'Audio and transcript are stored on your machine.' : 'The original transcript and parsed segments are stored on your machine.'}</p></div></div>{m.source_type === 'audio' && <div className="transcript-hint"><Clock3 size={16} /><p>Click a timestamp to jump to that moment in the recording.</p></div>}<p className="accuracy-note">Use the source text or recording to verify names, dates, and other important details.</p></aside>
    </div>}
  </>;
}

createRoot(document.getElementById('root')!).render(<React.StrictMode><AuthGate>{(user, signOut) => <App key={user.id} user={user} onSignOut={signOut} />}</AuthGate></React.StrictMode>);
