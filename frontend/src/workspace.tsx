import { createContext, useContext, useEffect, useRef, useState, type Dispatch, type ReactNode, type SetStateAction } from 'react';
import { navigation, type Page } from './project-data';

export type Panel = { kind: 'decision' | 'task' | 'example-meeting'; id: string };
export type Location = { page: Page; meeting?: string; panel?: Panel; at?: number };

function parseLocation(): Location {
  const [path, query = ''] = window.location.hash.slice(1).split('?');
  const [page, meeting] = path.split('/');
  const validPage = navigation.find(n => n.id === page)?.id || 'overview';
  const raw = new URLSearchParams(query).get('record')?.split(':');
  const kind = raw?.[0];
  const panel = raw?.[1] && ['decision','task','example-meeting'].includes(kind || '') ? { kind: kind as Panel['kind'], id: raw[1] } : undefined;
  const search = new URLSearchParams(query);
  const at = search.has('t') ? Number(search.get('t')) : undefined;
  return { page: validPage, meeting: validPage === 'meetings' ? meeting : undefined, panel, at: at !== undefined && Number.isFinite(at) ? at : undefined };
}

export function useWorkspaceLocation() {
  const [location, setLocation] = useState<Location>(parseLocation);
  useEffect(() => {
    const read = () => setLocation(parseLocation());
    window.addEventListener('popstate', read);
    window.addEventListener('hashchange', read);
    return () => { window.removeEventListener('popstate', read); window.removeEventListener('hashchange', read); };
  }, []);
  function go(next: Location, replace = false) {
    const path = `${next.page}${next.meeting ? '/' + encodeURIComponent(next.meeting) : ''}`;
    const params = new URLSearchParams();
    if (next.panel) params.set('record', `${next.panel.kind}:${next.panel.id}`);
    if (next.meeting && next.at !== undefined) params.set('t', String(Math.floor(next.at)));
    const query = params.toString() ? '?' + params.toString() : '';
    const hash = '#' + path + query;
    if (window.location.hash !== hash) window.history[replace ? 'replaceState' : 'pushState']({ decisiontrail: true, panelDepth: next.panel ? (window.history.state?.panelDepth || 0) + 1 : 0 }, '', hash);
    setLocation(next);
  }
  function closePanel() {
    const depth = window.history.state?.panelDepth || 0;
    if (depth > 0) window.history.go(-depth);
    else go({ ...location, panel: undefined }, true);
  }
  return { location, go, closePanel };
}

type WorkspaceActions = {
  openDecision: (id: string) => void; openTask: (id: string) => void;
  openExampleMeeting: (id: string) => void; navigate: (page: Page) => void;
  openMeetingAt: (id: string, seconds: number | null) => void;
  memory: Map<string, unknown>;
};
const Workspace = createContext<WorkspaceActions | null>(null);
export function WorkspaceProvider({ children, actions }: { children: ReactNode; actions: Omit<WorkspaceActions, 'memory'> }) {
  const memory = useRef(new Map<string, unknown>());
  return <Workspace.Provider value={{ ...actions, memory: memory.current }}>{children}</Workspace.Provider>;
}
export function useWorkspace() {
  const value = useContext(Workspace);
  if (!value) throw new Error('WorkspaceProvider is required');
  return value;
}
// UI preferences stay in memory for this signed-in account; no private data is persisted in the browser.
export function useViewState<T>(key: string, initial: T): [T, Dispatch<SetStateAction<T>>] {
  const { memory } = useWorkspace();
  const [value, setValue] = useState<T>(() => memory.has(key) ? memory.get(key) as T : initial);
  const update: Dispatch<SetStateAction<T>> = next => setValue(previous => {
    const result = typeof next === 'function' ? (next as (p: T) => T)(previous) : next;
    memory.set(key, result); return result;
  });
  return [value, update];
}
