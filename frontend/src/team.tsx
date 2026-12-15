import { useEffect, useRef, useState, type KeyboardEvent } from 'react';
import { Check, ChevronsUpDown, FolderPlus, LoaderCircle, LockKeyhole, LogOut, Pencil, Plus, ShieldCheck, Trash2, UserPlus, Users, X } from 'lucide-react';
import { api, jsonBody } from './api';
import type { User } from './auth';
import './team.css';

export type Role = 'manager' | 'member';
export type Project = {
  id: string; name: string; description: string; created_at: string; role: Role;
  member_count: number; meeting_count: number;
};
export type Member = { user_id: string; name: string; email: string; role: Role; added_at: string; assigned_tasks: number };
export type Assignment = { userId: string | null; name: string };

export const roleLabel = (role: Role) => role === 'manager' ? 'Project Manager' : 'Team Member';
const initials = (name: string) => name.trim().split(/\s+/).slice(0, 2).map(part => part[0]).join('').toUpperCase() || '?';

const projectSummary = (project: Project) => `${project.role === 'manager' ? 'Manager' : 'Member'} · ${project.member_count} ${project.member_count === 1 ? 'member' : 'members'}`;

export function ProjectSwitcher({ projects, projectId, onSelect, onCreate }: { projects: Project[]; projectId: string | null; onSelect: (id: string) => void; onCreate: () => void }) {
  const current = projects.find(project => project.id === projectId);
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const items = () => Array.from(root.current?.querySelectorAll<HTMLButtonElement>('[role^="menuitem"]') || []);

  useEffect(() => {
    if (!open) return;
    const active = items().find(item => item.getAttribute('aria-checked') === 'true') || items()[0];
    active?.focus();
    const outside = (event: PointerEvent) => { if (!root.current?.contains(event.target as Node)) setOpen(false); };
    document.addEventListener('pointerdown', outside);
    return () => document.removeEventListener('pointerdown', outside);
  }, [open]);

  function close(refocus = true) { setOpen(false); if (refocus) trigger.current?.focus(); }
  function choose(id: string) { close(); if (id !== projectId) onSelect(id); }
  function keys(event: KeyboardEvent) {
    const list = items(); const index = list.indexOf(document.activeElement as HTMLButtonElement);
    const move = (next: number) => { event.preventDefault(); list[(next + list.length) % list.length]?.focus(); };
    if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); close(); }
    else if (event.key === 'Tab') close(false);
    else if (event.key === 'ArrowDown') move(index + 1);
    else if (event.key === 'ArrowUp') move(index - 1);
    else if (event.key === 'Home') move(0);
    else if (event.key === 'End') move(list.length - 1);
  }

  return <div className="project-switcher" ref={root}>
    <button ref={trigger} type="button" className="project-switcher-trigger" aria-haspopup="menu" aria-expanded={open}
      aria-label={`Current project: ${current?.name || 'No project'}. Switch project`}
      onClick={() => setOpen(value => !value)}
      onKeyDown={event => { if (event.key === 'ArrowDown' || event.key === 'ArrowUp') { event.preventDefault(); setOpen(true); } }}>
      <span className="workspace-emblem" aria-hidden="true">{current ? current.name.trim().slice(0, 1).toUpperCase() : '·'}</span>
      <span className="project-switcher-text">
        <strong title={current?.name}>{current?.name || 'No project'}</strong>
        <small>{current ? projectSummary(current) : 'Create a project to begin'}</small>
      </span>
      <ChevronsUpDown className="project-switcher-chevron" size={15} aria-hidden="true" />
    </button>
    {open && <div className="project-menu" role="menu" aria-label="Projects" onKeyDown={keys}>
      {projects.length > 0 && <div className="project-menu-heading" aria-hidden="true">Projects</div>}
      <div className="project-menu-list">
        {projects.map(project => <button key={project.id} type="button" role="menuitemradio" aria-checked={project.id === projectId} className="project-menu-item" onClick={() => choose(project.id)}>
          <span className="project-menu-emblem" aria-hidden="true">{project.name.trim().slice(0, 1).toUpperCase()}</span>
          <span className="project-menu-text"><span>{project.name}</span><small>{projectSummary(project)}</small></span>
          {project.id === projectId && <Check size={14} className="project-menu-check" aria-hidden="true" />}
        </button>)}
      </div>
      <div className="project-menu-separator" role="separator" />
      <button type="button" role="menuitem" className="project-menu-item project-menu-create" onClick={() => { close(false); onCreate(); }}>
        <span className="project-menu-emblem" aria-hidden="true"><Plus size={14} /></span><span className="project-menu-text"><span>New project</span></span>
      </button>
    </div>}
  </div>;
}

export function CreateProjectDialog({ close, created }: { close: () => void; created: (project: Project) => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  const [name, setName] = useState(''); const [description, setDescription] = useState('');
  const [busy, setBusy] = useState(false); const [error, setError] = useState('');
  useEffect(() => { const dialog = ref.current; dialog?.showModal(); return () => dialog?.close(); }, []);
  async function submit(event: React.FormEvent) {
    event.preventDefault(); setBusy(true); setError('');
    try { created(await api<Project>('/api/projects', jsonBody('POST', { name, description }))); }
    catch (problem) { setError((problem as Error).message); setBusy(false); }
  }
  return <dialog ref={ref} className="product-dialog" aria-labelledby="create-project-title" onCancel={event => { event.preventDefault(); if (!busy) close(); }}>
    <form onSubmit={submit}>
      <div className="dialog-heading"><div><div className="eyebrow">NEW PROJECT</div><h2 id="create-project-title">Create a project workspace</h2></div><button type="button" className="icon-button" aria-label="Close new project" disabled={busy} onClick={close}><X size={20} /></button></div>
      <p className="dialog-description">A project groups the meetings, decisions, tasks and people of one team. You become its first Project Manager.</p>
      <div className="preview-form">
        <label>Project name<input className="text-input" aria-label="Project name" required maxLength={80} value={name} disabled={busy} onChange={event => setName(event.target.value)} placeholder="e.g. Reporting release" /></label>
        <label>Description <small>Optional</small><textarea aria-label="Project description" rows={3} maxLength={500} value={description} disabled={busy} onChange={event => setDescription(event.target.value)} /></label>
      </div>
      {error && <p className="error-banner" role="alert">{error}</p>}
      <div className="dialog-actions"><button type="button" className="secondary" disabled={busy} onClick={close}>Cancel</button><button className="primary" disabled={busy || !name.trim()}>{busy ? <LoaderCircle className="spin" size={16} /> : <FolderPlus size={16} />}{busy ? 'Creating…' : 'Create project'}</button></div>
    </form>
  </dialog>;
}

/** Choose a project member, leave unassigned, or type the name of someone outside the project. */
export function AssigneeField({ label, members, value, onChange, disabled = false, suggestions = [] }: { label: string; members: Member[]; value: Assignment; onChange: (next: Assignment) => void; disabled?: boolean; suggestions?: string[] }) {
  const listId = `${label.replace(/\W+/g, '-').toLowerCase()}-suggestions`;
  const participants = suggestions.filter(name => !members.some(member => member.name.toLowerCase() === name.toLowerCase()));
  const typed = !value.userId && value.name !== '' && value.name !== 'Unassigned';
  const [other, setOther] = useState(typed);
  useEffect(() => { if (typed) setOther(true); }, [typed]);
  const stale = value.userId !== null && !members.some(member => member.user_id === value.userId);
  const selected = value.userId ? value.userId : other ? '__other' : '';
  return <div className="assignee-field">
    <label>{label}<select aria-label={label} value={selected} disabled={disabled} onChange={event => {
      const next = event.target.value;
      if (next === '__other') { setOther(true); onChange({ userId: null, name: '' }); }
      else if (next === '') { setOther(false); onChange({ userId: null, name: '' }); }
      else { setOther(false); onChange({ userId: next, name: members.find(member => member.user_id === next)?.name || '' }); }
    }}>
      <option value="">Unassigned</option>
      {stale && <option value={value.userId!} disabled>{value.name} · no longer a member</option>}
      {members.map(member => <option key={member.user_id} value={member.user_id}>{member.name} · {roleLabel(member.role)}</option>)}
      <option value="__other">{participants.length ? 'A participant or someone outside the project…' : 'Someone outside the project…'}</option>
    </select></label>
    {selected === '__other' && <input aria-label={`${label} name`} className="text-input" maxLength={80} placeholder="Type a name" list={participants.length ? listId : undefined} value={value.name} disabled={disabled} onChange={event => onChange({ userId: null, name: event.target.value })} />}
    {participants.length > 0 && <datalist id={listId}>{participants.map(name => <option key={name} value={name} />)}</datalist>}
    {stale && <small className="reassign-note">This person left the project. Choose a current member or another assignee.</small>}
  </div>;
}

export function ReassignmentFlag() {
  return <span className="reassign-flag" title="The assigned person was removed from this project">Needs reassignment</span>;
}

export function TeamScreen({ user, project, onProjectsChanged, onCreateProject }: { user: User; project: Project | null; onProjectsChanged: () => Promise<void>; onCreateProject: () => void }) {
  const [members, setMembers] = useState<Member[] | null>(null);
  const [email, setEmail] = useState(''); const [role, setRole] = useState<Role>('member');
  const [editing, setEditing] = useState(false); const [name, setName] = useState(''); const [description, setDescription] = useState('');
  const [removing, setRemoving] = useState('');
  const [busy, setBusy] = useState(false); const [error, setError] = useState(''); const [notice, setNotice] = useState('');
  const manager = project?.role === 'manager';

  async function loadMembers(id: string) {
    try { setMembers(await api<Member[]>(`/api/projects/${id}/members`)); }
    catch (problem) { setError((problem as Error).message); setMembers([]); }
  }
  useEffect(() => {
    setMembers(null); setError(''); setNotice(''); setEditing(false); setRemoving('');
    if (project) void loadMembers(project.id);
  }, [project?.id]);

  async function run(action: () => Promise<string | void>) {
    setBusy(true); setError(''); setNotice('');
    try { const message = await action(); if (message) setNotice(message); }
    catch (problem) { setError((problem as Error).message); }
    finally { setBusy(false); }
  }

  if (!project) return <>
    <section className="page-heading product-heading"><div><div className="eyebrow">PROJECT WORKSPACE</div><h1>Team & access</h1><p>Projects decide who can open meetings, decisions and tasks.</p></div></section>
    <div className="empty-state"><Users size={26} /><h3>You are not a member of any project</h3><p>Create a project, or ask a Project Manager to add your account by email.</p><button className="primary" onClick={onCreateProject}><FolderPlus size={16} />Create a project</button></div>
  </>;

  const managers = members?.filter(member => member.role === 'manager').length || 0;
  return <>
    <section className="page-heading product-heading"><div><div className="eyebrow">PROJECT WORKSPACE</div><h1>Team & access</h1><p>Manage who can open this project’s meetings, decisions and tasks.</p></div><div className="heading-actions"><button className="secondary" onClick={onCreateProject}><FolderPlus size={16} />New project</button></div></section>
    {error && <p className="error-banner" role="alert">{error}</p>}
    {notice && <p className="success-notice" role="status">{notice}</p>}
    <section className="panel padded-panel project-summary">
      {editing ? <form className="preview-form" onSubmit={event => { event.preventDefault(); void run(async () => { await api(`/api/projects/${project.id}`, jsonBody('PATCH', { name, description })); await onProjectsChanged(); setEditing(false); return 'Project details saved.'; }); }}>
        <label>Project name<input className="text-input" aria-label="Project name" required maxLength={80} value={name} onChange={event => setName(event.target.value)} /></label>
        <label>Description<textarea aria-label="Project description" rows={2} maxLength={500} value={description} onChange={event => setDescription(event.target.value)} /></label>
        <div className="form-buttons"><button className="primary" disabled={busy || !name.trim()}><Check size={15} />Save details</button><button type="button" className="secondary" onClick={() => setEditing(false)}>Cancel</button></div>
      </form> : <div className="project-summary-row"><div><span className="eyebrow">CURRENT PROJECT</span><h2>{project.name}</h2><p className="inline-explanation">{project.description || 'No description.'}</p><small className="caption">{project.member_count} {project.member_count === 1 ? 'member' : 'members'} · {project.meeting_count} {project.meeting_count === 1 ? 'meeting' : 'meetings'} · You are a {roleLabel(project.role)}</small></div>{manager && <button className="secondary compact" onClick={() => { setName(project.name); setDescription(project.description); setEditing(true); }}><Pencil size={14} />Edit details</button>}</div>}
    </section>
    <section className="panel spaced-panel">
      <div className="panel-heading"><h2>Members <span className="muted-count">{members?.length ?? '…'}</span></h2><span className="caption">Only members can open this project’s records</span></div>
      {members === null ? <div className="loading"><LoaderCircle className="spin" />Loading members…</div> : members.map(member => {
        const self = member.user_id === user.id;
        const lastManager = member.role === 'manager' && managers <= 1;
        return <div className="member-row" key={member.user_id}>
          <span className="avatar">{initials(member.name)}</span>
          <div><strong>{member.name}{self && <span className="you-tag">You</span>}</strong><small>{member.email} · {member.assigned_tasks} assigned {member.assigned_tasks === 1 ? 'task' : 'tasks'}</small></div>
          {manager ? <select aria-label={`Role for ${member.name}`} className="role-select" value={member.role} disabled={busy || lastManager} title={lastManager ? 'A project must have at least one Project Manager.' : undefined} onChange={event => { const next = event.target.value as Role; void run(async () => { await api(`/api/projects/${project.id}/members/${member.user_id}`, jsonBody('PATCH', { role: next })); await loadMembers(project.id); if (self) await onProjectsChanged(); return `${member.name} is now a ${roleLabel(next)}.`; }); }}><option value="manager">Project Manager</option><option value="member">Team Member</option></select> : <span className="person-chip">{roleLabel(member.role)}</span>}
          {(manager || self) && (removing === member.user_id ? <span className="member-confirm"><span>{self ? 'Leave this project?' : `Remove ${member.name}?`}</span><button className="text-action danger-text" disabled={busy} onClick={() => void run(async () => {
            const result = await api<{ flagged_tasks: number; flagged_decisions: number }>(`/api/projects/${project.id}/members/${member.user_id}`, { method: 'DELETE' });
            setRemoving('');
            if (self) { await onProjectsChanged(); return; }
            await loadMembers(project.id); await onProjectsChanged();
            return `${member.name} was removed. ${result.flagged_tasks} ${result.flagged_tasks === 1 ? 'task' : 'tasks'} and ${result.flagged_decisions} ${result.flagged_decisions === 1 ? 'decision' : 'decisions'} were kept and flagged for reassignment.`;
          })}>Confirm</button><button className="text-action" onClick={() => setRemoving('')}>Cancel</button></span>
            : <button className="icon-button" aria-label={self ? 'Leave project' : `Remove ${member.name}`} title={lastManager ? 'A project must have at least one Project Manager.' : self ? 'Leave project' : 'Remove member'} disabled={busy || lastManager} onClick={() => setRemoving(member.user_id)}>{self ? <LogOut size={16} /> : <Trash2 size={16} />}</button>)}
        </div>;
      })}
      {manager && <form className="add-member-form" onSubmit={event => { event.preventDefault(); void run(async () => {
        const added = await api<Member>(`/api/projects/${project.id}/members`, jsonBody('POST', { email, role }));
        setEmail(''); setRole('member'); await loadMembers(project.id); await onProjectsChanged();
        return `${added.name} was added as a ${roleLabel(added.role)}.`;
      }); }}>
        <label>Add a registered user<input className="text-input" type="email" aria-label="Member email" required maxLength={254} placeholder="colleague@example.com" value={email} disabled={busy} onChange={event => setEmail(event.target.value)} /></label>
        <label>Role<select aria-label="New member role" value={role} disabled={busy} onChange={event => setRole(event.target.value as Role)}><option value="member">Team Member</option><option value="manager">Project Manager</option></select></label>
        <button className="primary" disabled={busy || !email.trim()}>{busy ? <LoaderCircle className="spin" size={16} /> : <UserPlus size={16} />}Add member</button>
      </form>}
      {manager && <p className="caption add-member-note">The person must already have a DecisionTrail account on this installation. No email is sent; the project appears in their project list at their next refresh.</p>}
    </section>
    <div className="two-columns spaced-panel">
      <section className="panel padded-panel"><ShieldCheck size={23} /><h3 className="small-heading">Project Manager</h3><p className="inline-explanation">Every action in the project: manage members and roles, record and reassign decisions, run local extraction, edit or delete any task, map speakers and delete meetings.</p></section>
      <section className="panel padded-panel"><LockKeyhole size={23} /><h3 className="small-heading">Team Member</h3><p className="inline-explanation">View project data, upload meetings, map speakers on their own uploads, create tasks and edit tasks assigned to them. Removing a member keeps their tasks and decisions and flags them for reassignment.</p></section>
    </div>
  </>;
}
