export async function api<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, { ...init, headers: { ...init?.headers, 'X-DecisionTrail-Request': '1' } });
  if (response.status === 401) window.dispatchEvent(new Event('auth-expired'));
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(typeof body.detail === 'string' ? body.detail : 'Something went wrong. Please try again.');
  }
  return response.status === 204 ? undefined as T : response.json();
}

export const jsonBody = (method: string, body: unknown): RequestInit => ({
  method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
});

// Background polls must not keep an idle session alive (SRS: 30-minute inactivity timeout).
export const background = <T,>(url: string, init?: RequestInit) =>
  api<T>(url, { ...init, headers: { ...init?.headers, 'X-DecisionTrail-Background': '1' } });
