import { test, expect, type APIRequestContext, type Page } from '@playwright/test';
import path from 'node:path';
import fs from 'node:fs';

const headers = { 'X-DecisionTrail-Request': '1' };
const password = 'Team workflow passphrase 2026';

async function registerAccount(request: APIRequestContext, name: string, email: string) {
  const directory = process.env.DECISIONTRAIL_TEST_DATA;
  if (!directory || !path.resolve(directory).startsWith(path.resolve('../work') + path.sep)) throw new Error('Set DECISIONTRAIL_TEST_DATA to an isolated server data folder under work/.');
  const status = await (await request.get('/api/auth/status')).json();
  const response = await request.post('/api/auth/register', { headers, data: {
    name, email, password,
    setup_code: status.setup_required ? fs.readFileSync(path.join(directory, 'owner-setup-code.txt'), 'utf8').trim() : '',
  } });
  expect(response.status()).toBe(201);
}

async function openPage(page: Page, name: string) {
  if (await page.getByRole('button', { name: 'Open navigation', exact: true }).isVisible()) await page.getByRole('button', { name: 'Open navigation', exact: true }).click();
  await page.getByRole('navigation', { name: 'Main navigation' }).getByRole('button', { name, exact: true }).click();
}

test('project members, roles, assignment and reassignment flags', async ({ page, browser }) => {
  const errors: string[] = [];
  page.on('pageerror', error => errors.push(error.message));
  const stamp = Date.now();
  const managerEmail = `manager-${stamp}@example.com`;
  const memberEmail = `member-${stamp}@example.com`;
  await registerAccount(page.request, 'Sara Manager', managerEmail);
  const memberContext = await browser.newContext();
  const memberPage = await memberContext.newPage();
  memberPage.on('pageerror', error => errors.push(error.message));
  await registerAccount(memberPage.request, 'Ahmed Member', memberEmail);

  // Manager creates a project and adds the member by email (UC-02).
  await page.goto('/#members');
  await expect(page.getByRole('heading', { name: 'Team & access', exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: /^Current project: .+\. Switch project$/ })).toBeVisible();
  await page.getByRole('button', { name: /^Current project:/ }).click();
  await page.getByRole('menuitem', { name: 'New project', exact: true }).click();
  await page.getByLabel('Project name').fill(`Release team ${stamp}`);
  await page.getByRole('button', { name: 'Create project', exact: true }).click();
  await expect(page.locator('.project-summary h2')).toHaveText(`Release team ${stamp}`);
  await page.getByLabel('Member email').fill('nobody-registered@example.com');
  await page.getByRole('button', { name: 'Add member', exact: true }).click();
  await expect(page.getByRole('alert')).toContainText('No registered user found with this email.');
  await page.getByLabel('Member email').fill(memberEmail);
  await page.getByRole('button', { name: 'Add member', exact: true }).click();
  await expect(page.getByText('Ahmed Member was added as a Team Member.')).toBeVisible();
  await expect(page.getByLabel('Role for Sara Manager')).toBeDisabled();
  await expect(page.locator('.member-row')).toHaveCount(2);

  // A transcript imported here belongs to the selected project.
  await openPage(page, 'Meetings');
  await page.getByRole('button', { name: /Import text transcript/ }).click();
  await page.getByLabel('Meeting title').fill('Release planning');
  await page.getByLabel('Or paste transcript text').fill('1\n00:00:01,000 --> 00:00:03,000\nAhmed will update the release tests.\n');
  await page.getByRole('button', { name: 'Import transcript', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Release planning', exact: true })).toBeVisible();
  await page.getByRole('tab', { name: 'Tasks', exact: true }).click();
  await page.getByLabel('Task title').fill('Update the release tests');
  await page.getByLabel('Task assignee', { exact: true }).selectOption({ label: 'Ahmed Member · Team Member' });
  await page.getByRole('button', { name: 'Save task', exact: true }).click();
  const assigned = page.locator('.meeting-task-row').filter({ hasText: 'Update the release tests' });
  await expect(assigned).toContainText('Ahmed Member');
  await page.getByLabel('Task title').fill('Approve the release');
  await page.getByLabel('Task assignee', { exact: true }).selectOption({ label: 'Sara Manager · Project Manager' });
  await page.getByRole('button', { name: 'Save task', exact: true }).click();
  await expect(page.locator('.meeting-task-row')).toHaveCount(2);

  // The Team Member sees the project, can edit only their task and cannot record decisions.
  await memberPage.goto('/#meetings');
  await memberPage.getByRole('button', { name: /^Current project:/ }).click();
  await memberPage.getByRole('menuitemradio', { name: new RegExp(`^Release team ${stamp}`) }).click();
  await expect(memberPage.getByRole('button', { name: `Current project: Release team ${stamp}. Switch project` })).toBeVisible();
  await memberPage.getByRole('button', { name: 'Open Release planning', exact: true }).click();
  await expect(memberPage.getByRole('button', { name: 'Delete', exact: true })).toHaveCount(0);
  await memberPage.getByRole('tab', { name: 'Decisions', exact: true }).click();
  await expect(memberPage.getByText('Only Project Managers record decisions')).toBeVisible();
  await expect(memberPage.getByRole('button', { name: 'Extract decisions' })).toHaveCount(0);
  await memberPage.getByRole('tab', { name: 'Tasks', exact: true }).click();
  const memberTask = memberPage.locator('.meeting-task-row').filter({ hasText: 'Update the release tests' });
  await expect(memberTask).toContainText('Ahmed Member (you)');
  await expect(memberTask.getByRole('button', { name: 'Delete', exact: true })).toHaveCount(0);
  await expect(memberPage.locator('.meeting-task-row').filter({ hasText: 'Approve the release' }).getByRole('button', { name: 'Edit', exact: true })).toHaveCount(0);
  await memberTask.getByRole('button', { name: 'Edit', exact: true }).click();
  await memberPage.getByLabel('Task status').selectOption('In Progress');
  await memberPage.getByRole('button', { name: 'Save changes', exact: true }).click();
  await expect(memberTask).toContainText('In Progress');

  // Removing the member keeps the task and flags it for reassignment (REQ-8).
  await openPage(page, 'Team & access');
  await page.getByRole('button', { name: 'Remove Ahmed Member', exact: true }).click();
  await page.getByRole('button', { name: 'Confirm', exact: true }).click();
  await expect(page.getByText('1 task and 0 decisions were kept and flagged for reassignment.')).toBeVisible();
  await expect(page.locator('.member-row')).toHaveCount(1);
  await openPage(page, 'Meetings');
  await page.getByRole('button', { name: 'Open Release planning', exact: true }).click();
  await page.getByRole('tab', { name: 'Tasks', exact: true }).click();
  await expect(assigned).toContainText('Needs reassignment');
  await assigned.getByRole('button', { name: 'Edit', exact: true }).click();
  await expect(page.getByText('This person left the project.')).toBeVisible();
  await page.getByLabel('Task assignee', { exact: true }).selectOption({ label: 'Sara Manager · Project Manager' });
  await page.getByRole('button', { name: 'Save changes', exact: true }).click();
  await expect(assigned).not.toContainText('Needs reassignment');
  await expect(assigned).toContainText('Sara Manager (you)');

  // The removed member no longer has access.
  await memberPage.reload();
  await expect(memberPage.getByText('This meeting is no longer available.')).toBeVisible();

  await page.setViewportSize({ width: 390, height: 844 });
  await openPage(page, 'Team & access');
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.screenshot({ path: '../work/team-access-mobile.png', fullPage: true });
  expect(errors).toEqual([]);
  await memberContext.close();
});
