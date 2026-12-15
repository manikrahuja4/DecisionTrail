import { test, expect, type APIRequestContext } from '@playwright/test';
import path from 'node:path';
import fs from 'node:fs';

// Live tracking screens against an isolated server. Decisions are seeded manually through the API
// so the browser checks do not depend on the local language model.
const H = { 'X-DecisionTrail-Request': '1' };

async function seed(request: APIRequestContext, testData: string) {
  const setup = await (await request.get('/api/auth/status')).json();
  const registered = await request.post('/api/auth/register', { headers: H, data: {
    name: 'Workspace Reviewer', email: `ui-${Date.now()}@example.com`, password: 'Workspace review passphrase 2026',
    setup_code: setup.setup_required ? fs.readFileSync(path.join(testData, 'owner-setup-code.txt'), 'utf8').trim() : '',
  } });
  expect(registered.status()).toBe(201);
  const project = await (await request.post('/api/projects', { headers: H, data: { name: `Tracking ${Date.now()}` } })).json();
  const transcript = '[00:00:01] Sara: We decided to migrate the reporting database to Postgres.\n[00:00:06] Ahmed: I will handle the migration.\n[00:00:11] Sara: The dashboard launch depends on the migration, so we launch after it.\n';
  const meeting = await (await request.post('/api/meetings/import', { headers: H, multipart: {
    project_id: project.id, title: 'Kick-off', meeting_date: '2026-12-01', participants: 'Sara, Ahmed',
    file: { name: 'kickoff.txt', mimeType: 'text/plain', buffer: Buffer.from(transcript) } } })).json();
  const decision = async (text: string, segment: number) => (await (await request.post(`/api/meetings/${meeting.id}/decisions`, { headers: H, data: { text, evidence_segment_id: segment, owner: 'Unassigned' } })).json());
  const migrate = await decision('Migrate the reporting database to Postgres', 0);
  const launch = await decision('Launch the new dashboard', 2);
  expect((await request.post(`/api/projects/${project.id}/dependencies`, { headers: H, data: { upstream_decision_id: migrate.id, downstream_decision_id: launch.id } })).status()).toBe(201);
  return { project, meeting, migrate, launch, admin: Boolean(registered.ok() && (await (await request.get('/api/auth/me')).json()).is_admin) };
}

test('live decisions, status changes, derived risk, alerts, tasks, review, graph and settings', async ({ page, request }) => {
  const testData = process.env.DECISIONTRAIL_TEST_DATA;
  if (!testData || !path.resolve(testData).startsWith(path.resolve('../work') + path.sep)) throw new Error('Use an isolated test server and data directory under work/.');
  const data = await seed(request, testData);
  await page.context().addCookies((await request.storageState()).cookies);
  const errors: string[] = [];
  page.on('pageerror', e => errors.push(e.message));
  await page.goto('/');
  const nav = page.getByRole('navigation', { name: 'Main navigation' });
  async function go(name: string) { if (!await nav.isVisible()) await page.getByRole('button', { name: 'Open navigation', exact: true }).click(); await nav.getByRole('button', { name, exact: true }).click(); }
  // Select the seeded project.
  await page.getByRole('button', { name: /^Current project:/ }).click();
  await page.getByRole('menuitemradio', { name: new RegExp(`^${data.project.name}`) }).click();

  await expect(page.getByRole('heading', { name: 'Overview', exact: true })).toBeVisible();
  await expect(page.locator('.metric-total-decisions strong')).toHaveText('2');
  await page.screenshot({ path: '../work/project-overview-desktop.png', fullPage: true });

  await go('Decisions');
  await expect(page.locator('.decision-table tbody tr')).toHaveCount(2);
  await page.getByLabel('Search decisions').fill('dashboard');
  await expect(page.locator('.decision-table tbody tr')).toHaveCount(1);
  await page.getByLabel('Search decisions').fill('');
  await expect(page.locator('.decision-table tbody tr')).toHaveCount(2);

  // Manual status change with a reason (UC-07), shown in the timeline with history.
  await page.getByRole('button', { name: 'Open Migrate the reporting database to Postgres', exact: true }).click();
  const drawer = page.getByRole('dialog', { name: 'Record details' });
  await expect(drawer.getByRole('heading', { name: 'Migrate the reporting database to Postgres' })).toBeVisible();
  await drawer.getByRole('button', { name: 'Change status', exact: true }).click();
  await page.getByLabel('New status').selectOption('Blocked');
  await page.getByLabel('Reason').fill('DBA unavailable');
  await page.getByRole('button', { name: 'Change status', exact: true }).last().click();
  await expect(drawer.locator('.record-status-row')).toContainText('Blocked');
  await expect(drawer.locator('.evidence-timeline article')).toHaveCount(2);
  await expect(drawer.locator('.evidence-timeline')).toContainText('DBA unavailable');
  await page.screenshot({ path: '../work/decision-evidence-desktop.png', fullPage: true });
  await drawer.getByRole('button', { name: 'Close record', exact: true }).click();

  // Derived At Risk on the dependant (dashed pill) and the Derived filter.
  const launchRow = page.locator('.decision-table tbody tr').filter({ hasText: 'Launch the new dashboard' });
  await expect(launchRow.locator('.derived-pill')).toContainText('At Risk');
  await page.getByRole('button', { name: 'Derived', exact: true }).click();
  await expect(page.locator('.decision-table tbody tr')).toHaveCount(1);
  await page.getByRole('button', { name: 'Clear filters', exact: true }).click();

  // Alerts and the unread bell (UC-10).
  await expect(page.locator('.bell-count')).toBeVisible();
  await go('Alerts');
  await expect(page.locator('.alert-list article').first()).toBeVisible();
  await expect(page.locator('.alert-list')).toContainText('Blocked');
  await page.getByRole('button', { name: 'Mark all read', exact: true }).click();
  await expect(page.locator('.bell-count')).toHaveCount(0);

  // Standalone task, then linked to a meeting (UC-13).
  await go('Tasks');
  await page.getByRole('button', { name: 'Add task', exact: true }).click();
  await page.getByLabel('Title').fill('Write the rollback plan');
  await page.getByRole('button', { name: 'Create task', exact: true }).click();
  await expect(drawer.getByRole('heading', { name: 'Write the rollback plan' })).toBeVisible();
  await expect(drawer).toContainText('Standalone task');
  await drawer.getByLabel('Link a meeting').selectOption({ label: 'Kick-off' });
  await drawer.getByRole('button', { name: 'Link', exact: true }).click();
  await expect(drawer.locator('.drawer-section').filter({ hasText: 'Meetings' })).toContainText('Kick-off');
  await expect(drawer.locator('.audit-row')).toHaveCount(2);
  await drawer.getByRole('button', { name: 'Close record', exact: true }).click();
  await page.getByRole('button', { name: 'Board', exact: true }).click();
  await expect(page.locator('.task-board>div')).toHaveCount(5);

  await go('Review queue');
  await expect(page.getByRole('heading', { name: 'Review queue', exact: true })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Nothing to review' })).toBeVisible();

  await go('Knowledge graph');
  await expect(page.getByRole('heading', { name: 'Knowledge graph', exact: true })).toBeVisible();
  await page.getByLabel('Filter by decision status').selectOption('Blocked');
  await page.screenshot({ path: '../work/knowledge-graph-desktop.png', fullPage: true });

  await go('Settings');
  await expect(page.getByRole('heading', { name: 'Settings', exact: true })).toBeVisible();
  if (data.admin) {
    await page.getByRole('tab', { name: 'Backups', exact: true }).click();
    await page.getByRole('button', { name: 'Create backup now', exact: true }).click();
    await expect(page.getByRole('status')).toContainText('created and verified', { timeout: 60_000 });
  }

  // Evidence jumps to the transcript timestamp.
  await page.goto(`/#meetings/${data.meeting.id}?t=11`);
  await expect(page.getByRole('heading', { name: 'Kick-off', exact: true })).toBeVisible();
  await expect(page.locator('.segment.jump-target')).toContainText('dashboard launch');
  await page.getByRole('tab', { name: 'Cross-meeting updates', exact: true }).click();
  await expect(page.getByRole('heading', { name: /Cross-meeting updates/ })).toBeVisible();

  await page.setViewportSize({ width: 390, height: 844 });
  for (const name of ['Overview', 'Decisions', 'Tasks', 'Knowledge graph', 'Alerts', 'Review queue', 'Team & access', 'Settings', 'Help & getting started', 'Meetings']) {
    await go(name);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `${name} should fit a mobile viewport`).toBe(true);
    if (name === 'Overview') await page.screenshot({ path: '../work/project-overview-mobile.png', fullPage: true });
  }
  expect(errors).toEqual([]);
});
