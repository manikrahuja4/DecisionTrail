import { useEffect, useState, type ReactNode } from 'react';
import { ArrowRight, AudioLines, Eye, EyeOff, KeyRound, LoaderCircle, LockKeyhole, ShieldCheck } from 'lucide-react';
import './auth.css';

export type User = { id: string; name: string; email: string };

export function AuthGate({ children }: { children: (user: User, signOut: () => Promise<void>) => ReactNode }) {
  const [user, setUser] = useState<User | null | undefined>(undefined);
  const [setup, setSetup] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let alive = true;
    async function refresh() {
      try {
        const [response, status] = await Promise.all([fetch('/api/auth/me'), fetch('/api/auth/status')]);
        if (!status.ok || (!response.ok && response.status !== 401)) throw new Error('Unable to connect. Check that DecisionTrail is running and try again.');
        const current = response.ok ? await response.json() : null;
        const settings = await status.json();
        if (alive) { setUser(current); setSetup(settings.setup_required); setError(''); }
      } catch (e) { if (alive) { setError((e as Error).message); setUser(undefined); } }
    }
    const expired = () => { setUser(null); setNotice('Your session has ended. Sign in to continue.'); };
    const channel = new BroadcastChannel('decisiontrail-auth');
    channel.onmessage = () => { setUser(undefined); refresh(); };
    window.addEventListener('auth-expired', expired);
    window.addEventListener('focus', refresh);
    refresh();
    return () => { alive = false; channel.close(); window.removeEventListener('auth-expired', expired); window.removeEventListener('focus', refresh); };
  }, [attempt]);
  function broadcast() { const channel = new BroadcastChannel('decisiontrail-auth'); channel.postMessage('changed'); channel.close(); }
  async function signOut() {
    const response = await fetch('/api/auth/logout', { method: 'POST', headers: { 'X-DecisionTrail-Request': '1' } });
    if (!response.ok) throw new Error('Could not sign out. Please try again.');
    setUser(null); setNotice('You have been signed out.'); broadcast();
  }
  if (user) return children(user, signOut);
  if (user === undefined) return <div className="auth-loading"><span className="brand-mark"><AudioLines /></span>{error ? <><p role="alert">{error}</p><button className="primary" onClick={() => setAttempt(x => x + 1)}>Try again</button></> : <><LoaderCircle className="spin" /><p>Opening your workspace…</p></>}</div>;
  return <AuthScreen setup={setup} notice={notice} onSuccess={result => { setUser(result); setSetup(false); setNotice(''); broadcast(); }} />;
}

function AuthScreen({ setup, notice, onSuccess }: { setup: boolean; notice: string; onSuccess: (user: User) => void }) {
  const [register, setRegister] = useState(setup);
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [code, setCode] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function submit(e: React.FormEvent) {
    e.preventDefault(); setError('');
    if (register && password !== confirm) { setError('Your passwords do not match.'); return; }
    setBusy(true);
    try {
      const response = await fetch(`/api/auth/${register ? 'register' : 'login'}`, {
        method: 'POST', headers: { 'Content-Type': 'application/json', 'X-DecisionTrail-Request': '1' },
        body: JSON.stringify(register ? { name, email, password, setup_code: code } : { email, password }),
      });
      const result = await response.json();
      if (!response.ok) throw new Error(typeof result.detail === 'string' ? result.detail : 'Check your details and try again.');
      setPassword(''); setConfirm(''); setCode(''); onSuccess(result);
    } catch (e) { setError((e as Error).message || 'Unable to connect. Please try again.'); }
    finally { setBusy(false); }
  }
  return <div className="auth-shell"><section className="auth-story">
    <div className="brand"><span className="brand-mark"><AudioLines size={23} /></span>DecisionTrail<span className="brand-dot">.</span></div>
    <div className="auth-story-content"><span className="eyebrow">SPACE FOR YOUR CONVERSATIONS</span><h1>Good conversations<br />deserve a<br /><em>private space.</em></h1><p>Keep your recordings, transcripts, and the details that matter together in your own workspace.</p><div className="auth-visual" aria-hidden="true"><div className="auth-wave">{Array.from({ length: 31 }, (_, i) => <i key={i} style={{ height: `${12 + ((i * 17 + 11) % 49)}px` }} />)}</div><span><LockKeyhole size={15} />Your meetings. Your access.</span></div></div>
    <div className="auth-story-footer"><ShieldCheck size={18} /><span>Local transcription. Account-protected access.</span></div>
    </section><section className="auth-form-panel"><div className="auth-form-wrap">
    <span className="auth-lock"><LockKeyhole size={23} /></span><div className="eyebrow">{register ? 'YOUR WORKSPACE STARTS HERE' : 'WELCOME BACK'}</div><h2>{register ? 'Create your account' : 'Sign in to DecisionTrail'}</h2><p className="auth-intro">{register ? 'A place for your meetings, accessible only to you.' : 'Pick up where your last conversation left off.'}</p>
    {notice && <p className="auth-notice" role="status">{notice}</p>}
    <form onSubmit={submit}>
      {register && <div className="auth-field"><label htmlFor="account-name">Full name</label><input id="account-name" className="text-input" autoComplete="name" required maxLength={80} value={name} disabled={busy} onChange={e => setName(e.target.value)} placeholder="Your name" /></div>}
      <div className="auth-field"><label htmlFor="account-email">Email address</label><input id="account-email" className="text-input" type="email" autoComplete="username" required maxLength={254} value={email} disabled={busy} onChange={e => setEmail(e.target.value)} placeholder="you@example.com" /></div>
      <div className="auth-field"><label htmlFor="account-password">Password</label><div className="password-input"><input id="account-password" className="text-input" type={showPassword ? 'text' : 'password'} autoComplete={register ? 'new-password' : 'current-password'} required minLength={register ? 12 : 1} maxLength={128} value={password} disabled={busy} onChange={e => setPassword(e.target.value)} placeholder={register ? 'At least 12 characters' : 'Enter your password'} /><button type="button" aria-label={showPassword ? 'Hide password' : 'Show password'} onClick={() => setShowPassword(v => !v)}>{showPassword ? <EyeOff size={18} /> : <Eye size={18} />}</button></div>{register && <small>Use a unique passphrase of at least 12 characters.</small>}</div>
      {register && <div className="auth-field"><label htmlFor="account-confirm">Confirm password</label><input id="account-confirm" className="text-input" type="password" autoComplete="new-password" required maxLength={128} value={confirm} disabled={busy} onChange={e => setConfirm(e.target.value)} placeholder="Re-enter your password" /></div>}
      {register && setup && <div className="auth-field setup-field"><label htmlFor="setup-code"><KeyRound size={14} />Workspace setup code</label><input id="setup-code" className="text-input" autoComplete="off" type="password" required maxLength={200} value={code} disabled={busy} onChange={e => setCode(e.target.value)} placeholder="Enter your installation code" /><small>The installation owner has this one-time code. It links existing recordings to the first account.</small></div>}
      {error && <div className="error-banner" role="alert">{error}</div>}
      <button className="primary auth-submit" disabled={busy}>{busy ? <LoaderCircle size={18} className="spin" /> : null}{busy ? 'Please wait…' : register ? 'Create account' : 'Sign in'}{!busy && <ArrowRight size={17} />}</button>
    </form>
    <p className="auth-switch">{register ? 'Already have an account?' : 'New to DecisionTrail?'} <button disabled={busy} onClick={() => { setRegister(v => !v); setError(''); setPassword(''); setConfirm(''); }}>{register ? 'Sign in' : 'Create an account'}</button></p>
    <p className="auth-private"><ShieldCheck size={14} />Your recordings are never shared with other accounts.</p>
    </div></section></div>;
}
