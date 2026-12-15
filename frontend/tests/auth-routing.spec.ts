import { test, expect, type APIRequestContext, type Page } from '@playwright/test';
import fs from 'node:fs';
import path from 'node:path';

const password = 'Routing test passphrase 2026';

async function account(request: APIRequestContext) {
  const directory = process.env.DECISIONTRAIL_TEST_DATA;
  if (!directory || !path.resolve(directory).startsWith(path.resolve('../work') + path.sep)) throw new Error('Use isolated test data under work/.');
  const status = await (await request.get('/api/auth/status')).json();
  const email = `route-${crypto.randomUUID()}@example.com`;
  const response = await request.post('/api/auth/register', { headers: { 'X-DecisionTrail-Request': '1' }, data: {
    name: 'Route Reviewer', email, password,
    setup_code: status.setup_required ? fs.readFileSync(path.join(directory, 'owner-setup-code.txt'), 'utf8').trim() : '',
  } });
  expect(response.status()).toBe(201);
  return { email, user: await response.json() };
}

async function signIn(page: Page, email: string) {
  await page.getByLabel('Email address').fill(email);
  await page.getByLabel('Password', { exact: true }).fill(password);
  await page.getByRole('button', { name: 'Sign in', exact: true }).click();
}

test('signed-out routes and browser history always identify the displayed account form', async ({ page, request }) => {
  await account(request); // Ensure normal login defaults; the browser remains anonymous.
  const privateReads: string[] = [];
  page.on('request', r => { if (r.url().includes('/api/meetings')) privateReads.push(r.url()); });
  await page.goto('/#overview');
  await expect(page.getByRole('heading', { name: 'Sign in to DecisionTrail', exact: true })).toBeVisible();
  await expect(page).toHaveURL(/\/#login$/);
  await page.getByRole('button', { name: 'Create an account', exact: true }).click();
  await expect(page).toHaveURL(/\/#register$/);
  await expect(page.getByRole('heading', { name: 'Create your account', exact: true })).toBeVisible();
  await page.goBack();
  await expect(page).toHaveURL(/\/#login$/);
  await expect(page.getByRole('heading', { name: 'Sign in to DecisionTrail', exact: true })).toBeVisible();
  await page.goForward();
  await expect(page).toHaveURL(/\/#register$/);
  await page.reload();
  await expect(page.getByRole('heading', { name: 'Create your account', exact: true })).toBeVisible();
  await page.goto('/#meetings/00000000-0000-0000-0000-000000000001');
  await expect(page).toHaveURL(/\/#login$/);
  await expect(page.getByRole('heading', { name: 'Sign in to DecisionTrail', exact: true })).toBeVisible();
  expect(privateReads).toEqual([]);
});

test('logout replaces the private URL, Back stays signed out, and login opens overview', async ({ page, request }) => {
  const { email } = await account(request);
  await page.goto('/#login');
  await signIn(page, email);
  await expect(page).toHaveURL(/\/#overview$/);
  await page.getByRole('navigation', { name: 'Main navigation' }).getByRole('button', { name: 'Meetings', exact: true }).click();
  await expect(page).toHaveURL(/\/#meetings$/);
  await page.getByRole('button', { name: 'Sign out', exact: true }).click();
  await expect(page).toHaveURL(/\/#login$/);
  await expect(page.getByText('You have been signed out.')).toBeVisible();
  await page.goBack();
  await expect(page).toHaveURL(/\/#login$/);
  await expect(page.getByRole('heading', { name: 'Sign in to DecisionTrail', exact: true })).toBeVisible();
  expect((await page.request.get('/api/meetings')).status()).toBe(401);
  await page.reload();
  await signIn(page, email);
  await expect(page).toHaveURL(/\/#overview$/);
});

test('deep links and expired sessions resume for the same account, never a different known account', async ({ page, request }) => {
  const first = await account(request);
  const second = await account(request);
  await page.goto('/#tasks');
  await expect(page).toHaveURL(/\/#login$/);
  await signIn(page, first.email);
  await expect(page).toHaveURL(/\/#tasks$/);
  await expect(page.getByRole('heading', { name: 'Tasks', exact: true })).toBeVisible();
  async function expire() {
    const response = await page.request.post('/api/auth/logout', { headers: { 'X-DecisionTrail-Request': '1' } });
    expect(response.ok()).toBe(true);
    await page.evaluate(() => window.dispatchEvent(new Event('focus')));
    await expect(page).toHaveURL(/\/#login$/);
    await expect(page.getByRole('heading', { name: 'Sign in to DecisionTrail', exact: true })).toBeVisible();
  }
  await expire();
  await signIn(page, first.email);
  await expect(page).toHaveURL(/\/#tasks$/);
  await expire();
  await signIn(page, second.email);
  await expect(page).toHaveURL(/\/#overview$/);
});

test('another tab and delayed session responses cannot restore a signed-out workspace URL', async ({ page, request }) => {
  const { user } = await account(request);
  await page.context().addCookies((await request.storageState()).cookies);
  await page.goto('/#meetings');
  await expect(page.getByRole('heading', { name: 'Meetings', exact: true })).toBeVisible();
  const other = await page.context().newPage();
  await other.goto('/#tasks');
  await expect(other.getByRole('heading', { name: 'Tasks', exact: true })).toBeVisible();
  let release: () => void = () => {};
  let entered: () => void = () => {};
  const delayed = new Promise<void>(resolve => { release = resolve; });
  const started = new Promise<void>(resolve => { entered = resolve; });
  let intercept = true;
  await page.route('**/api/auth/me', async route => {
    if (!intercept) { await route.continue(); return; }
    intercept = false; entered(); await delayed;
    // Deliberately return stale identity after real server logout to test the version guard.
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(user) });
  });
  try {
    await page.evaluate(() => window.dispatchEvent(new Event('focus')));
    await started;
    await page.getByRole('button', { name: 'Sign out', exact: true }).click();
    await expect(page).toHaveURL(/\/#login$/);
    await expect(other).toHaveURL(/\/#login$/);
    const staleDelivered = page.waitForResponse(r => r.url().endsWith('/api/auth/me') && r.status() === 200);
    release(); await staleDelivered;
    await expect(page.getByRole('heading', { name: 'Sign in to DecisionTrail', exact: true })).toBeVisible();
    await expect(page).toHaveURL(/\/#login$/);
    await page.reload();
    await expect(page).toHaveURL(/\/#login$/);
  } finally {
    release(); await other.close();
  }
});
