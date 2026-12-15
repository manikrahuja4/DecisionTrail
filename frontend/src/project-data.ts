// Illustrative UI data only. Never merge these records into meeting storage.
export const decisionStatuses = ['Active', 'At Risk', 'Blocked', 'Delayed', 'Completed', 'Cancelled', 'Superseded'] as const;
export type DecisionStatus = typeof decisionStatuses[number];
export type Decision = {
  id: string; title: string; owner: string; deadline: string; status: DecisionStatus;
  reason: string; dependency: string; evidence: string; speaker: string; meeting: string;
  at: string; source: 'Direct' | 'Derived'; overdue?: boolean; replaces?: string;
};
export const decisions: Decision[] = [
  { id: 'D-001', title: 'Migrate Oracle to PostgreSQL', owner: 'Ahmed', deadline: '30 Apr 2026', status: 'Delayed', reason: 'Prepare the data platform for the reporting release.', dependency: 'DBA availability', evidence: 'Let’s push the migration to 30 April.', speaker: 'Sara', meeting: 'M4 · Revised delivery plan', at: '08:32', source: 'Direct' },
  { id: 'D-002', title: 'Release the new reporting module', owner: 'Sara', deadline: '15 May 2026', status: 'At Risk', reason: 'Give the team access to the new reporting workflow.', dependency: 'D-001 · Database migration', evidence: 'The DBA is on leave this month, so the migration cannot start.', speaker: 'Ahmed', meeting: 'M3 · Dependency review', at: '14:06', source: 'Derived' },
  { id: 'D-003', title: 'Complete the security review', owner: 'Hamza', deadline: '10 Apr 2026', status: 'Blocked', reason: 'Confirm deployment meets the security requirements.', dependency: 'Security approval', evidence: 'We can’t start until security approves.', speaker: 'Hamza', meeting: 'M3 · Dependency review', at: '19:12', source: 'Direct' },
  { id: 'D-004', title: 'Validate the reporting test cases', owner: 'Unassigned', deadline: '28 Mar 2026', status: 'Active', reason: 'Check the release against the agreed acceptance criteria.', dependency: 'Test dataset', evidence: 'We will validate the reporting test cases.', speaker: 'Sara', meeting: 'M1 · Planning', at: '24:10', source: 'Direct', overdue: true },
  { id: 'D-005', title: 'Approve the migration checklist', owner: 'Ahmed', deadline: '25 Mar 2026', status: 'Completed', reason: 'Agree on the steps before starting the migration.', dependency: 'Review by the project team', evidence: 'The checklist review is finished.', speaker: 'Ahmed', meeting: 'M2 · Progress check', at: '06:18', source: 'Direct' },
  { id: 'D-006', title: 'Build the legacy reporting adapter', owner: 'Hamza', deadline: '—', status: 'Cancelled', reason: 'The legacy adapter is no longer required.', dependency: '—', evidence: 'We are dropping the legacy adapter.', speaker: 'Sara', meeting: 'M4 · Revised delivery plan', at: '17:40', source: 'Direct' },
  { id: 'D-007', title: 'Use the previous reporting layout', owner: 'Sara', deadline: '—', status: 'Superseded', reason: 'A revised layout was agreed as a separate decision.', dependency: '—', evidence: 'Use the revised reporting layout instead.', speaker: 'Sara', meeting: 'M4 · Revised delivery plan', at: '21:03', source: 'Direct', replaces: 'D-008 · Adopt the revised reporting layout' },
  { id: 'D-008', title: 'Adopt the revised reporting layout', owner: 'Sara', deadline: '08 May 2026', status: 'Active', reason: 'Replace the previous layout with the newly agreed design.', dependency: 'D-002 · Reporting release', evidence: 'Use the revised reporting layout instead.', speaker: 'Sara', meeting: 'M4 · Revised delivery plan', at: '21:03', source: 'Direct' },
];
export const decisionHistory = [
  { meeting: 'M1 · Planning', date: '18 Mar', status: 'Active', time: '12:18', speaker: 'Sara → Ahmed', quote: 'We will move from Oracle to PostgreSQL by 30 March. Ahmed, can you lead it? → Yes, I’ll handle it.', note: 'Decision created · Ahmed accepts ownership · Due 30 March' },
  { meeting: 'M2 · Progress check', date: '24 Mar', status: 'At Risk', time: '10:42', speaker: 'Sara', quote: 'The DBA might not be available next week.', note: 'Possible resource risk · Work has not stopped' },
  { meeting: 'M3 · Dependency review', date: '29 Mar', status: 'Blocked', time: '14:06', speaker: 'Ahmed', quote: 'The DBA is on leave this month, so the migration cannot start.', note: 'Direct blocker · Reporting module receives derived risk' },
  { meeting: 'M4 · Revised delivery plan', date: '02 Apr', status: 'Delayed', time: '08:32', speaker: 'Sara', quote: 'Let’s push the migration to 30 April.', note: 'Postponement confirmed · Previous deadline retained: 30 March' },
];
export const taskStatuses = ['To Do', 'In Progress', 'Blocked', 'Completed', 'Cancelled'] as const;
export type TaskStatus = typeof taskStatuses[number];
export type Task = { id: string; title: string; description: string; assignee: string; due: string; status: TaskStatus; decision: string; meeting: string; progress: number; history: boolean };
export const tasks: Task[] = [
  { id: 'T-001', title: 'Prepare the migration plan', description: 'List the migration steps, checks and rollback procedure.', assignee: 'Ahmed', due: '12 Apr 2026', status: 'In Progress', decision: 'D-001', meeting: 'M1 · Planning', progress: 45, history: true },
  { id: 'T-002', title: 'Confirm DBA availability', description: 'Agree a new availability window with the DBA.', assignee: 'Sara', due: '06 Apr 2026', status: 'Blocked', decision: 'D-001', meeting: 'M3 · Dependency review', progress: 0, history: true },
  { id: 'T-003', title: 'Review security requirements', description: 'Gather the outstanding deployment approvals.', assignee: 'Hamza', due: '08 Apr 2026', status: 'To Do', decision: 'D-003', meeting: 'M3 · Dependency review', progress: 0, history: false },
  { id: 'T-004', title: 'Review the migration checklist', description: 'Record the agreed checks before migration begins.', assignee: 'Ahmed', due: '25 Mar 2026', status: 'Completed', decision: 'D-005', meeting: 'M2 · Progress check', progress: 100, history: true },
  { id: 'T-005', title: 'Prepare the legacy adapter test', description: 'Testing for the cancelled adapter work.', assignee: 'Hamza', due: '—', status: 'Cancelled', decision: 'D-006', meeting: 'M4 · Revised delivery plan', progress: 0, history: true },
];
export const navigation = [
  { id: 'overview', title: 'Overview', group: 'WORKSPACE' },
  { id: 'meetings', title: 'Meetings', group: 'WORKSPACE' },
  { id: 'decisions', title: 'Decisions', group: 'WORKSPACE' },
  { id: 'tasks', title: 'Tasks', group: 'WORKSPACE' },
  { id: 'graph', title: 'Knowledge graph', group: 'INTELLIGENCE' },
  { id: 'alerts', title: 'Alerts', group: 'INTELLIGENCE' },
  { id: 'review', title: 'Review queue', group: 'INTELLIGENCE' },
  { id: 'members', title: 'Team & access', group: 'MANAGE' },
  { id: 'settings', title: 'Settings', group: 'MANAGE' },
  { id: 'guide', title: 'Help & getting started', group: 'MANAGE' },
] as const;
export type Page = typeof navigation[number]['id'];
