import React, { useEffect, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { ArrowDownToLine, ArrowLeft, ArrowUpRight, AudioLines, Check, ChevronRight, Clock3, FileAudio, FileText, FolderOpen, Headphones, LoaderCircle, Plus, RefreshCw, Search, ShieldCheck, Upload, X } from 'lucide-react';
import './styles.css';
import { AuthGate, type User } from './auth';

type Segment = { id: number; start: number; end: number; text: string };
type Meeting = {
  id: string; title: string; filename: string; created_at: string;
  status: 'queued' | 'processing' | 'completed' | 'failed'; stage: string;
  progress: number; size_bytes: number; duration: number | null;
  processing_seconds: number | null; error: string | null; model: string;
  segments?: Segment[];
};
type Health = { worker_online: boolean; model: string; device: string };
const active = (m: Meeting) => ['queued', 'processing'].includes(m.status);
const time = (seconds: number) => {
  const n = Math.floor(seconds);
  return n >= 3600 ? `${Math.floor(n / 3600)}:${String(Math.floor(n / 60) % 60).padStart(2, '0')}:${String(n % 60).padStart(2, '0')}` : `${Math.floor(n / 60)}:${String(n % 60).padStart(2, '0')}`;
};
const date = (value: string) => new Intl.DateTimeFormat(undefined, { month: 'short', day: 'numeric', year: 'numeric' }).format(new Date(value));

async function api<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, { ...init, headers: { ...init?.headers, 'X-DecisionTrail-Request': '1' } });
  if (response.status === 401) window.dispatchEvent(new Event('auth-expired'));
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(typeof body.detail === 'string' ? body.detail : 'Something went wrong. Please try again.');
  }
  return response.json();
}

function Badge({ status }: { status: Meeting['status'] }) {
  return <span className={`badge ${status}`}><span />{({ queued: 'Queued', processing: 'Transcribing', completed: 'Ready', failed: 'Needs attention' })[status]}</span>;
}

function App({ user, onSignOut }: { user: User; onSignOut: () => Promise<void> }) {
  const [meetings, setMeetings] = useState<Meeting[]>([]);
  const [health, setHealth] = useState<Health | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState('');
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [selected, setSelected] = useState<Meeting | null>(null);
  const [query, setQuery] = useState('');
  const [filter, setFilter] = useState('all');
  const [showUpload, setShowUpload] = useState(false);
  const [guide, setGuide] = useState(false);

  useEffect(() => {
    let alive = true;
    let timer: ReturnType<typeof setTimeout>;
    async function refresh() {
      try {
        const [list, status] = await Promise.all([api<Meeting[]>('/api/meetings'), api<Health>('/api/health')]);
        if (alive) { setMeetings(list); setHealth(status); setLoaded(true); setError(''); }
      } catch (e) { if (alive) { setError((e as Error).message + ' Check that the local server is running.'); setLoaded(true); } }
      if (alive) timer = setTimeout(refresh, 2500);
    }
    refresh();
    return () => { alive = false; clearTimeout(timer); };
  }, []);

  useEffect(() => {
    setSelected(null);
    if (!selectedId) return;
    let alive = true;
    let timer: ReturnType<typeof setTimeout>;
    async function refresh() {
      try {
        const result = await api<Meeting>(`/api/meetings/${selectedId}`);
        if (alive) {
          setSelected(result);
          if (active(result)) timer = setTimeout(refresh, 1500);
        }
      } catch (e) { if (alive) setError((e as Error).message); }
    }
    refresh();
    return () => { alive = false; clearTimeout(timer); };
  }, [selectedId]);

  function openMeeting(id: string) { setGuide(false); setSelectedId(id); }
  const finished = meetings.filter(m => m.status === 'completed');
  const minutes = Math.round(finished.reduce((total, m) => total + (m.duration || 0), 0) / 60);
  const visible = meetings.filter(m => (filter === 'all' || (filter === 'processing' ? active(m) : m.status === filter)) && `${m.title} ${m.filename}`.toLowerCase().includes(query.toLowerCase()));

  return <div className="app-shell">
    <aside className="sidebar">
      <a href="#" className="brand" onClick={e => { e.preventDefault(); setSelectedId(null); setGuide(false); }}><span className="brand-mark"><AudioLines size={23} /></span>DecisionTrail<span className="brand-dot">.</span></a>
      <div className="workspace-label">YOUR WORKSPACE</div>
      <nav aria-label="Main navigation">
        <button className={!guide ? 'nav-item selected' : 'nav-item'} onClick={() => { setSelectedId(null); setGuide(false); }}><FolderOpen size={18} />Meetings<span className="nav-count">{meetings.length}</span></button>
        <button className={guide ? 'nav-item selected' : 'nav-item'} onClick={() => { setGuide(true); setSelectedId(null); }}><FileText size={18} />Help & getting started</button>
      </nav>
      <div className="sidebar-note"><span className="note-icon"><ShieldCheck size={21} /></span><strong>Your conversations.<br />Your machine.</strong><p>Recordings are transcribed locally and saved in your workspace.</p><span className="local-label"><i />LOCAL PROCESSING</span></div>
      <div className="workspace-user"><span className="avatar">{user.name.slice(0, 2).toUpperCase()}</span><div><strong>{user.name}</strong><small title={user.email}>{user.email}</small></div></div>
    </aside>
    <div className="main-shell">
      <header className="topbar"><div className="breadcrumb">Workspace<ChevronRight size={14} /><span>{guide ? 'Help & getting started' : selectedId ? 'Meeting transcript' : 'Meetings'}</span></div><div className="topbar-account"><div className="connection"><span className={health?.worker_online ? 'online' : 'offline'} />{health?.worker_online ? 'Transcription ready' : health ? 'Processing unavailable' : 'Connecting…'}</div><button className="signout-button" onClick={async () => { try { await onSignOut(); } catch { setError('Could not sign out. Please try again.'); } }}>Sign out</button></div></header>
      <main>
        {error && <div className="error-banner" role="alert">{error}</div>}
        {health && !health.worker_online && <div className="notice">Transcription is temporarily unavailable. Your recordings will stay queued until processing resumes.</div>}
        {guide ? <Guide /> : selectedId ? selected ? <MeetingDetail meeting={selected} onBack={() => setSelectedId(null)} onRetry={async () => {
          try { const result = await api<Meeting>(`/api/meetings/${selected.id}/retry`, { method: 'POST' }); setSelectedId(null); setTimeout(() => setSelectedId(result.id), 0); } catch (e) { setError((e as Error).message); }
        }} /> : <div className="loading"><LoaderCircle className="spin" />Loading meeting…</div> : <>
          <section className="page-heading"><div><div className="eyebrow">THE START OF EVERY DECISION</div><h1>Your meeting library</h1><p>Bring your conversations together. Keep every word within reach.</p></div><button className="primary" onClick={() => setShowUpload(true)}><Plus size={18} />New meeting</button></section>
          <section className="intro-grid">
            <button className="upload-card" onClick={() => setShowUpload(true)}><span className="upload-icon"><Upload size={25} strokeWidth={1.7} /></span><div><h2>Turn a recording into a transcript</h2><p>Upload your meeting audio. We’ll take it from here.</p><span className="format-label">WAV, MP3, M4A & more <span>·</span> Up to 100 MB</span></div><span className="circle-arrow"><ArrowUpRight size={23} /></span></button>
            <div className="summary-card"><div className="summary-top"><span>WORKSPACE AT A GLANCE</span><AudioLines size={20} /></div><div className="stats"><div><strong>{finished.length.toString().padStart(2, '0')}</strong><span>Transcripts ready</span></div><div><strong>{minutes}<small> min</small></strong><span>Audio transcribed</span></div></div><p><i />{meetings.filter(active).length ? `${meetings.filter(active).length} recording(s) in the queue` : 'Ready for your next conversation'}</p></div>
          </section>
          <section className="library">
            <div className="section-heading"><h2>All meetings <span>{meetings.length}</span></h2><label className="search"><Search size={17} /><input aria-label="Search meetings" placeholder="Search meetings…" value={query} onChange={e => setQuery(e.target.value)} /></label></div>
            <div className="filter-row" role="group" aria-label="Filter meetings">{[['all', 'All recordings'], ['completed', 'Ready'], ['processing', 'In progress'], ['failed', 'Needs attention']].map(([value, label]) => <button key={value} className={filter === value ? 'filter active' : 'filter'} onClick={() => setFilter(value)}>{label}</button>)}</div>
            {!loaded ? <div className="loading"><LoaderCircle className="spin" />Loading your meetings…</div> : visible.length ? <div className="table-wrap"><table><thead><tr><th>MEETING</th><th>DATE ADDED</th><th>DURATION</th><th>STATUS</th><th><span className="sr-only">Open</span></th></tr></thead><tbody>{visible.map(m => <tr key={m.id}><td><button className="meeting-link" onClick={() => openMeeting(m.id)}><span className="file-icon"><FileAudio size={21} /></span><span><strong>{m.title}</strong><small>{m.filename}</small></span></button></td><td>{date(m.created_at)}</td><td>{m.duration !== null ? time(m.duration) : '—'}</td><td><Badge status={m.status} /></td><td><button className="icon-button" aria-label={`Open ${m.title}`} onClick={() => openMeeting(m.id)}><ChevronRight size={18} /></button></td></tr>)}</tbody></table></div> : <div className="empty-state"><div className="empty-art"><span /><span /><span /><span /><span /><span /><span /><span /><span /><span /><span /><span /><span /></div><h3>{meetings.length ? 'No matching meetings' : 'Every trail starts with a conversation'}</h3><p>{meetings.length ? 'Try another search or choose a different filter.' : 'Add your first recording to create a searchable, timestamped transcript.'}</p>{!meetings.length && <button className="secondary" onClick={() => setShowUpload(true)}><Plus size={16} />Upload your first meeting</button>}</div>}
          </section>
          <div className="bottom-note"><Headphones size={16} /><span>English transcription. Searchable conversations. All in one place.</span></div>
        </>}
      </main>
    </div>
    {showUpload && <UploadDialog onClose={() => setShowUpload(false)} onUploaded={m => { setMeetings(prev => [m, ...prev]); setShowUpload(false); openMeeting(m.id); }} />}
  </div>;
}

function UploadDialog({ onClose, onUploaded }: { onClose: () => void; onUploaded: (m: Meeting) => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState(0);
  const [dragging, setDragging] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => { dialog.current?.showModal(); return () => dialog.current?.close(); }, []);
  function choose(value?: File) {
    if (!value) return;
    if (value.size > 100 * 1024 * 1024) { setError('Choose a recording smaller than 100 MB.'); return; }
    if (!value.size) { setError('This file is empty. Choose a recording containing speech.'); return; }
    if (!/\.(wav|mp3|m4a|flac|ogg|webm|aac|mp4)$/i.test(value.name)) { setError('Choose WAV, MP3, M4A, FLAC, OGG, WebM, AAC, or MP4.'); return; }
    setFile(value); setError(''); if (!title) setTitle(value.name.replace(/\.[^.]+$/, '').slice(0, 120));
  }
  function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!file || busy) return;
    setBusy(true); setError('');
    const data = new FormData(); data.append('file', file); data.append('title', title);
    const xhr = new XMLHttpRequest(); xhr.open('POST', '/api/meetings');
    xhr.setRequestHeader('X-DecisionTrail-Request', '1');
    xhr.upload.onprogress = e => { if (e.lengthComputable) setProgress(Math.round(e.loaded / e.total * 100)); };
    xhr.onload = () => {
      setBusy(false);
      if (xhr.status === 401) { window.dispatchEvent(new Event('auth-expired')); return; }
      let body;
      try { body = JSON.parse(xhr.responseText); } catch { setError('The server returned an unexpected response. Please try again.'); return; }
      if (xhr.status >= 200 && xhr.status < 300) onUploaded(body);
      else setError(typeof body.detail === 'string' ? body.detail : 'Upload failed. Please try again.');
    };
    xhr.onerror = () => { setBusy(false); setError('Could not reach the server. Check your connection and try again.'); };
    xhr.send(data);
  }
  return <dialog ref={dialog} className="upload-dialog" onCancel={e => { e.preventDefault(); if (!busy) onClose(); }}>
    <form onSubmit={submit}><div className="dialog-heading"><div><div className="eyebrow">NEW MEETING</div><h2>Add a conversation</h2></div><button type="button" className="icon-button" aria-label="Close upload" disabled={busy} onClick={onClose}><X size={21} /></button></div><p className="dialog-description">Upload a recording to create your local transcript.</p>
      <label className="field-label" htmlFor="meeting-title">Meeting title</label><input id="meeting-title" className="text-input" placeholder="e.g. Weekly project check-in" maxLength={120} value={title} disabled={busy} onChange={e => setTitle(e.target.value)} />
      <input ref={input} type="file" className="sr-only" accept=".wav,.mp3,.m4a,.flac,.ogg,.webm,.aac,.mp4" aria-label="Audio file" disabled={busy} onChange={e => choose(e.target.files?.[0])} />
      <button type="button" disabled={busy} className={`dropzone ${dragging ? 'dragging' : ''}`} onClick={() => input.current?.click()} onDragOver={e => { e.preventDefault(); if (!busy) setDragging(true); }} onDragLeave={() => setDragging(false)} onDrop={e => { e.preventDefault(); setDragging(false); if (!busy) choose(e.dataTransfer.files[0]); }}>
        <span className="upload-icon">{file ? <FileAudio size={26} /> : <Upload size={26} />}</span><strong>{file ? file.name : 'Drop your recording here'}</strong><span>{file ? `${(file.size / 1024 / 1024).toFixed(1)} MB · Click to choose another file` : 'or click to browse files'}</span><small>Up to 100 MB · 60 minutes · English audio</small>
      </button>
      {error && <div role="alert" className="error-banner">{error}</div>}
      {busy && <div className="upload-progress" role="status"><span>{progress === 100 ? 'Saving recording…' : `Uploading… ${progress}%`}</span><progress max={100} value={progress} /></div>}
      <div className="privacy-line"><ShieldCheck size={16} />Your audio stays on this machine.</div><div className="dialog-actions"><button type="button" className="secondary" disabled={busy} onClick={onClose}>Cancel</button><button type="submit" className="primary" disabled={!file || busy}>{busy ? <LoaderCircle className="spin" size={17} /> : <AudioLines size={17} />}{busy ? 'Uploading…' : 'Create transcript'}</button></div>
    </form>
  </dialog>;
}

function MeetingDetail({ meeting: m, onBack, onRetry }: { meeting: Meeting; onBack: () => void; onRetry: () => void }) {
  const player = useRef<HTMLAudioElement>(null);
  const [query, setQuery] = useState('');
  const [position, setPosition] = useState(0);
  const [playError, setPlayError] = useState('');
  const segments = m.segments || [];
  async function seek(seconds: number) {
    if (!player.current) return;
    player.current.currentTime = seconds;
    try { await player.current.play(); setPlayError(''); } catch { setPlayError('Use the audio player’s play button to listen to this recording.'); }
  }
  return <>
    <button className="back-link" onClick={onBack}><ArrowLeft size={16} />All meetings</button>
    <section className="page-heading detail-heading"><div><div className="eyebrow">MEETING TRANSCRIPT</div><h1>{m.title}</h1><p>{date(m.created_at)}<span className="dot-separator">·</span>{m.duration ? `${time(m.duration)} recording` : m.filename}</p></div><Badge status={m.status} /></section>
    {active(m) ? <div className="processing-card" role="status"><div className="processing-symbol"><AudioLines size={36} /></div><h2>{m.status === 'queued' ? 'Your recording is in the queue' : m.stage}</h2><p>{m.status === 'queued' ? 'Transcription will begin as soon as your recording reaches the front of the queue.' : 'You can leave this page. Your transcript will be saved here.'}</p><progress max={100} value={m.progress} /><small>{m.progress > 0 ? `${Math.round(m.progress)}% of the audio processed` : 'Preparing your transcript…'}</small></div> : m.status === 'failed' ? <div className="processing-card failure"><FileAudio size={35} /><h2>Let’s try that again</h2><p>{m.error}</p><button className="primary" onClick={onRetry}><RefreshCw size={17} />Retry transcription</button></div> : <div className="detail-grid">
      <section className="transcript-card"><div className="transcript-toolbar"><h2><FileText size={18} />Transcript <span>{segments.length} {segments.length === 1 ? 'segment' : 'segments'}</span></h2><div className="exports"><a className="secondary compact" href={`/api/meetings/${m.id}/export?format=txt`}><ArrowDownToLine size={15} />TXT</a><a className="secondary compact" href={`/api/meetings/${m.id}/export?format=srt`}><ArrowDownToLine size={15} />SRT</a></div></div><div className="transcript-search"><Search size={17} /><input aria-label="Search transcript" placeholder="Find something in this conversation…" value={query} onChange={e => setQuery(e.target.value)} /></div>
      <div className="segments">{segments.length ? segments.filter(s => s.text.toLowerCase().includes(query.toLowerCase())).map(s => <div key={s.id} className={`segment ${position >= s.start && position < s.end ? 'current' : ''}`}><button className="timestamp" onClick={() => seek(s.start)} aria-label={`Play from ${time(s.start)}`}>{time(s.start)}</button><p>{s.text}</p></div>) : <div className="no-speech"><Headphones size={28} /><h3>No speech detected</h3><p>Try a recording with clearer speech and less background noise.</p></div>}{segments.length > 0 && !segments.some(s => s.text.toLowerCase().includes(query.toLowerCase())) && <p className="no-results">No transcript segments match your search.</p>}</div>
      <div className="player"><span><Headphones size={16} />Listen to the recording</span><audio ref={player} controls preload="metadata" src={`/api/meetings/${m.id}/audio`} onTimeUpdate={() => setPosition(player.current?.currentTime || 0)} onError={() => setPlayError('Audio playback could not load. Refresh the page and try again.')} />{playError && <p role="alert">{playError}</p>}</div></section>
      <aside className="recording-info"><h3>Recording details</h3><dl><dt>Original file</dt><dd>{m.filename}</dd><dt>Duration</dt><dd>{time(m.duration || 0)}</dd><dt>Language</dt><dd>English</dd><dt>Transcription time</dt><dd>{time(m.processing_seconds || 0)}</dd></dl><div className="info-divider" /><div className="verified"><ShieldCheck size={20} /><div><strong>Processed locally</strong><p>Audio and transcript are stored on your machine.</p></div></div><div className="transcript-hint"><Clock3 size={16} /><p>Click a timestamp to jump to that moment in the recording.</p></div><p className="accuracy-note">Use the recording to verify names, dates, and other important details.</p></aside>
    </div>}
  </>;
}

function Guide() {
  return <><section className="page-heading"><div><div className="eyebrow">GETTING STARTED</div><h1>Make more of every conversation</h1><p>Everything you need to upload, review, and find your meeting transcripts.</p></div></section><section className="guide-card"><h2>Your first transcript in three steps</h2>{[['01', 'Add your recording', 'Choose an English recording up to 100 MB and 60 minutes. Add a title to keep your library organized.'], ['02', 'Let us handle the transcription', 'Recordings are processed privately on your machine, one at a time. Your progress is saved while you browse your library.'], ['03', 'Find the moment that matters', 'Search the transcript, select a timestamp to listen, and download your conversation as TXT or SRT.']].map(([n,t,d]) => <div className="guide-step" key={n}><span>{n}</span><div><h3>{t}</h3><p>{d}</p></div><Check size={18} /></div>)}</section><section className="roadmap-card"><span className="eyebrow">BETTER RECORDINGS</span><h2>A little clarity goes a long way</h2><p>Record close to the microphone, keep background noise low, and let each person finish speaking. Clear audio makes your transcript easier to review.</p><p>Your original recording stays available alongside the transcript, so you can always return to the source.</p></section></>;
}

createRoot(document.getElementById('root')!).render(<React.StrictMode><AuthGate>{(user, signOut) => <App key={user.id} user={user} onSignOut={signOut} />}</AuthGate></React.StrictMode>);
