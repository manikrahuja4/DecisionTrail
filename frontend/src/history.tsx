import { useEffect, useState } from 'react';
import { LoaderCircle } from 'lucide-react';
import { api } from './api';

type HistoryRow = { id: string; change_type: string; previous_status: string | null; new_status: string | null;
  previous_owner: string | null; new_owner: string | null; previous_deadline: string | null; new_deadline: string | null;
  actor_name: string | null; reason: string | null; created_at: string; quote: string | null; evidence_start: number | null };

const seconds = (value: number | null | undefined) => value == null ? '—'
  : `${Math.floor(value / 60)}:${String(Math.floor(value % 60)).padStart(2, '0')}`;

export function DecisionHistory({ decisionId }: { decisionId: string }) {
  const [rows, setRows] = useState<HistoryRow[] | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    api<{ history: HistoryRow[] }>(`/api/decisions/${decisionId}/history`)
      .then(result => setRows(result.history)).catch(err => setError(err.message));
  }, [decisionId]);
  if (error) return <p className="form-error">{error}</p>;
  if (!rows) return <div className="loading"><LoaderCircle className="spin" size={14} />Loading history…</div>;
  return <ol className="decision-history-list">{rows.map(row => <li key={row.id}>
    <strong>{row.change_type === 'created' ? 'Recorded' : `Changed ${row.change_type.replaceAll('+', ' and ')}`}</strong>
    <span> · {new Date(row.created_at).toLocaleString()}{row.actor_name ? ` · ${row.actor_name}` : ''}</span>
    {row.change_type === 'created' ? <p>Status {row.new_status}; owner {row.new_owner || 'Unassigned'}{row.new_deadline ? `; due ${row.new_deadline}` : ''}</p> : <p>
      {row.previous_owner !== row.new_owner && <>Owner <del>{row.previous_owner || 'Unassigned'}</del> → {row.new_owner || 'Unassigned'}. </>}
      {row.previous_deadline !== row.new_deadline && <>Deadline <del>{row.previous_deadline || 'none'}</del> → {row.new_deadline || 'none'}. </>}
      {row.previous_status !== row.new_status && <>Status <del>{row.previous_status}</del> → {row.new_status}.</>}
    </p>}
    {row.quote && <blockquote className="meeting-decision-evidence">[{seconds(row.evidence_start)}] {row.quote}</blockquote>}
    {row.reason && <small>Reason: {row.reason}</small>}
  </li>)}</ol>;
}
