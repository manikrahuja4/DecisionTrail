import { useEffect, useRef, useState } from 'react';
import { ArrowLeft, ArrowRight, AudioLines, ClipboardList, FileText, GitBranch, Search, X } from 'lucide-react';
import { decisions, decisionHistory, navigation, tasks, type Page } from './project-data';
import { DecisionDetail, TaskForm, StatePill } from './project-ui';
import { useWorkspace, type Panel } from './workspace';

export function CommandMenu({ meetings, examples, close, navigate, openMeeting }: { meetings: { id: string; title: string }[]; examples: boolean; close: () => void; navigate: (p: Page) => void; openMeeting: (id: string) => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const [query, setQuery] = useState(''); const [index, setIndex] = useState(0);
  const { openDecision, openTask } = useWorkspace();
  const all = [
    ...navigation.map(n => ({ id: n.id, label: n.title, type: 'Go to', icon: ArrowRight, run: () => navigate(n.id) })),
    ...meetings.map(m => ({ id: m.id, label: m.title, type: 'Your meeting', icon: AudioLines, run: () => openMeeting(m.id) })),
    ...(examples ? decisions.map(d => ({ id: d.id, label: d.title, type: 'Example decision', icon: GitBranch, run: () => openDecision(d.id) })) : []),
    ...(examples ? tasks.map(t => ({ id: t.id, label: t.title, type: 'Example task', icon: ClipboardList, run: () => openTask(t.id) })) : []),
  ];
  const items = all.filter(i => `${i.label} ${i.type} ${i.id}`.toLowerCase().includes(query.toLowerCase())).slice(0, 10);
  useEffect(() => { ref.current?.showModal(); input.current?.focus(); return () => ref.current?.close(); }, []);
  function choose(i: number) { items[i]?.run(); close(); }
  return <dialog ref={ref} className="command-menu" onCancel={close} onClick={e => { if (e.target === e.currentTarget) close(); }} onKeyDown={e => {
    if (e.key === 'ArrowDown') { e.preventDefault(); setIndex(v => Math.min(v + 1, items.length - 1)); }
    if (e.key === 'ArrowUp') { e.preventDefault(); setIndex(v => Math.max(v - 1, 0)); }
    if (e.key === 'Enter') { e.preventDefault(); choose(index); }
  }}><div className="command-input"><Search size={20} /><input ref={input} role="combobox" aria-label="Search workspace" aria-expanded={true} aria-controls="workspace-results" aria-activedescendant={items[index] ? `command-${items[index].id}` : undefined} placeholder="Find a meeting, decision, or page…" value={query} onChange={e => { setQuery(e.target.value); setIndex(0); }} /><button aria-label="Close search" onClick={close}><kbd>Esc</kbd></button></div><div className="command-results" role="listbox" id="workspace-results" aria-label="Workspace results">{items.length ? items.map((item, i) => { const Icon = item.icon; return <button role="option" aria-selected={index === i} id={`command-${item.id}`} key={`${item.type}-${item.id}`} onMouseEnter={() => setIndex(i)} onClick={() => choose(i)}><Icon size={18} /><span><strong>{item.label}</strong><small>{item.type}{item.type !== 'Go to' ? ` · ${item.id}` : ''}</small></span><ArrowRight size={15} /></button>; }) : <p className="command-empty">No matches. Try a meeting title or a page name.</p>}</div><footer><span><kbd>↑</kbd><kbd>↓</kbd> navigate <kbd>↵</kbd> open</span><span>Searches this workspace only</span></footer></dialog>;
}

export function RecordDrawer({ panel, close }: { panel: Panel; close: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  const { navigate, openDecision, openTask, openExampleMeeting } = useWorkspace();
  const [editTask, setEditTask] = useState(false);
  useEffect(() => { ref.current?.showModal(); return () => ref.current?.close(); }, []);
  useEffect(() => {
    ref.current?.scrollTo(0, 0); setEditTask(false);
    const heading = ref.current?.querySelector<HTMLElement>('h1');
    if (heading) { heading.tabIndex = -1; heading.focus({preventScroll:true}); }
  }, [panel.id, panel.kind]);
  const decision = decisions.find(d => d.id === panel.id);
  const task = tasks.find(t => t.id === panel.id);
  const meetingIndex = Number(panel.id.replace('M', '')) - 1;
  const meeting = decisionHistory[meetingIndex];
  return <dialog ref={ref} className="record-drawer" aria-label="Record details" onCancel={e => { e.preventDefault(); close(); }} onClick={e => { if (e.target === e.currentTarget) { const rect = e.currentTarget.getBoundingClientRect(); if (e.clientX < rect.left) close(); } }}>
    <div className="drawer-top"><button className="text-action" onClick={() => window.history.state?.panelDepth > 1 ? window.history.back() : close()}><ArrowLeft size={15} />{window.history.state?.panelDepth > 1 ? 'Previous record' : 'Back to workspace'}</button><span className="sample-tag">Example record</span><button className="icon-button" aria-label="Close record" onClick={close}><X size={19} /></button></div>
    <div className="drawer-body">{panel.kind === 'decision' && decision ? <DecisionDetail key={decision.id} decision={decision} back={close} navigate={navigate} /> : panel.kind === 'task' && task ? <>
      <div className="drawer-record-heading"><span className="record-id">{task.id} · MANUAL TASK</span><h1>{task.title}</h1><p>{task.description}</p><StatePill value={task.status} /><button className="secondary" onClick={() => setEditTask(true)}>Edit task</button></div>
      <dl className="definition-grid"><div><dt>Assignee</dt><dd>{task.assignee}</dd></div><div><dt>Due date</dt><dd>{task.due}</dd></div><div><dt>Progress</dt><dd>{task.progress}%</dd></div><div><dt>Creation source</dt><dd>Manual</dd></div></dl><div className="task-track"><i style={{width:`${task.progress}%`}} /></div>
      <section className="drawer-section"><h2>Connected records</h2><button className="connected-record" onClick={() => openDecision(task.decision)}><GitBranch size={18} /><span><strong>{decisions.find(d => d.id === task.decision)?.title}</strong><small>{task.decision} · Parent decision</small></span><ArrowRight size={16} /></button><button className="connected-record" onClick={() => openExampleMeeting(task.meeting.split(' · ')[0])}><FileText size={18} /><span><strong>{task.meeting}</strong><small>Source conversation · Illustrative</small></span><ArrowRight size={16} /></button></section>
      <section className="drawer-section"><h2>History</h2><div className="audit-row"><span /><div><strong>Task created manually</strong><p>Assigned to {task.assignee}. {task.history ? 'Meeting evidence retained with the task.' : 'No linked evidence in this example.'}</p><small>Example audit entry</small></div></div><p className="caption">Task completion does not automatically complete the parent decision.</p></section>
      {editTask && <TaskForm task={task} close={() => setEditTask(false)} />}
    </> : panel.kind === 'example-meeting' && meeting ? <><div className="drawer-record-heading"><span className="record-id">ILLUSTRATIVE MEETING · {panel.id}</span><h1>{meeting.meeting.split(' · ')[1]}</h1><p>{meeting.date} 2026 · Proposal example scenario</p></div><div className="example-source-note"><FileText size={17} /><p>This conversation is part of the example scenario. It is separate from your uploaded recordings.</p></div><section className="drawer-section"><h2>Evidence at {meeting.time}</h2><blockquote>“{meeting.quote}”</blockquote><span className="person-chip">{meeting.speaker} · {meeting.time}</span></section><section className="drawer-section"><h2>Connected decisions & tasks</h2><button className="connected-record" onClick={() => openDecision('D-001')}><GitBranch size={18} /><span><strong>Database migration</strong><small>D-001 · View the full decision trail</small></span><ArrowRight size={16} /></button>{tasks.filter(t => t.meeting.startsWith(panel.id)).map(t => <button className="connected-record" key={t.id} onClick={() => openTask(t.id)}><ClipboardList size={18} /><span><strong>{t.title}</strong><small>{t.id} · {t.assignee}</small></span><ArrowRight size={16} /></button>)}</section></> : <div className="unconnected"><h2>Record unavailable</h2><p>This example record could not be found.</p><button className="secondary" onClick={close}>Return to workspace</button></div>}</div>
  </dialog>;
}
