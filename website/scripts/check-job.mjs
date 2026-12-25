/**
 * Checks the recorded job (src/data/job-runs.json) and what the site says about
 * it: the figures on the homepage (src/data/home-story.js) and the round sheet
 * on /how-it-works (src/lib/job.js) have to be true of the recording. Run it after scripts/record-job.py.
 */
import assert from 'node:assert/strict';
import fs from 'node:fs';

const read = (path) => fs.readFileSync(new URL(path, import.meta.url), 'utf8');
const recorded = read('../src/data/job-runs.json');
// The site resolves this import with webpack; here the data goes in directly.
const source = read('../src/lib/job.js').replace(/^import recorded from .*$/m, `const recorded = ${recorded};`);
const {RUNS, SDK, TRADES, SUPPLIERS, duration, eventTime, roundsOf, stateAt} = await import(
  `data:text/javascript,${encodeURIComponent(source)}`
);
/** The runs where the page lets you open a message. */
const OPENED = ['quiet', 'revised', 'canceled'];
const wires = Object.fromEntries(
  OPENED.map((name) => [name, JSON.parse(read(`../static/data/job-wire/${name}.json`))]),
);
const end = (run) => stateAt(RUNS[run], duration(RUNS[run]));

const wanted = ['approved', ...OPENED];
assert.deepEqual(Object.keys(RUNS).sort(), wanted.sort());
for (const name of OPENED) assert.equal(wires[name].sdk, SDK, 'all files must come from the same recording');

for (const [name, run] of Object.entries(RUNS)) {
  assert.equal(stateAt(run, -1).companies, 0);
  let before = -1;
  for (const e of run) {
    assert.ok(e.t >= before, `${name}: events are out of order`);
    before = e.t;
    if (!wires[name]) continue;
    if (e.type === 'ask') assert.ok(wires[name].messages[e.id]?.request, `${name}: request ${e.id} has no message`);
    if (e.type === 'answer') assert.ok(wires[name].messages[e.id]?.response, `${name}: answer ${e.id} has no message`);
  }
}

const run = RUNS.approved;
const settled = stateAt(run, eventTime(run, 'settled'));
assert.equal(settled.companies, 6);
assert.equal(settled.round, 5);
assert.equal(settled.cost, settled.settled.cost, 'the running total must end at the settled total');
assert.ok(settled.settled.complete);
const last = end('approved');
assert.ok(last.bound.complete);
assert.equal(last.cost, last.bound.cost);

// The round sheet: the same story, laid out by round.
const sheet = (run) => roundsOf(RUNS[run]);
const asked = (round) => TRADES.filter((id) => round.cells[id]);
const normal = sheet('approved');
assert.equal(normal.length, 5);
assert.deepEqual(asked(normal[0]), ['mechanical'], 'mechanical is asked first, and alone');
assert.equal(asked(normal[1]).length, 3, 'its answer names three trades');
for (const name of ['approved', 'quiet', 'revised']) {
  const rounds = sheet(name);
  assert.equal(rounds.at(-1).cost, end(name).settled.cost, `${name}: the last total must be the settled one`);
}
assert.ok(normal.every((r) => !r.old && asked(r).every((id) => r.cells[id].state === 'answered')));
assert.equal(TRADES.filter((id) => end('approved').agents[id].state === 'approved').length, 6);
assert.equal(sheet('quiet').at(-1).cells.plumbing.state, 'late');
const before = sheet('revised').filter((r) => r.old);
const after = sheet('revised').filter((r) => !r.old);
assert.equal(before.length, 2, 'revision 5 comes out during round 2');
for (const id of before.flatMap(asked)) assert.ok(after.some((r) => r.cells[id]), `${id} is asked again for revision 5`);
assert.ok(asked(sheet('canceled').at(-1)).some((id) => sheet('canceled').at(-1).cells[id].state === 'stopped'));

// The homepage: one step for each round, then the approvals.
const {STEPS, PRICES, SAID} = await import(
  `data:text/javascript,${encodeURIComponent(read('../src/data/home-story.js'))}`
);
const dollars = (n) => `$${n.toLocaleString('en-US')}`;
assert.equal(STEPS.length, normal.length + 1);
const asIs = {};
normal.forEach((round, i) => {
  assert.equal(STEPS[i].total, round.cost, `step ${i + 1}: total`);
  for (const id of asked(round)) {
    const {cost} = round.cells[id];
    assert.equal(PRICES[id][i + 1], cost, `step ${i + 1}: the price of ${id}`);
    asIs[id] = cost;
  }
  const companies = Object.keys(asIs).length;
  assert.equal(STEPS[i].who, `${companies} ${companies === 1 ? 'company' : 'companies'}`);
});
assert.deepEqual(Object.keys(PRICES), TRADES);
const given = Object.values(PRICES).flatMap((p) => Object.keys(p)).length;
assert.equal(given, normal.flatMap(asked).length, 'the homepage shows no price that was never given');
assert.equal(STEPS.at(-1).total, last.bound.cost);
assert.ok(SAID[1].text.includes(dollars(PRICES.mechanical[1])));
assert.ok(SAID[2].text.includes(dollars(PRICES.electrical[2])));

// The lesson: the lines of the message are the recorded ones, and so is the route.
const {ASKED, MESSAGE, REPLIED, ROUTE} = await import(
  `data:text/javascript,${encodeURIComponent(read('../src/data/lesson.js'))}`
);
const question = RUNS[MESSAGE.run].find((e) => e.type === 'ask' && e.id === MESSAGE.id);
assert.deepEqual([question.by, question.to], ['contractor', 'electrical']);
const message = wires[MESSAGE.run].messages[MESSAGE.id];
const TACO_JOB = /https:\/\/[^ ]+\/v\d+/;
for (const {at, value} of [...ASKED, ...REPLIED]) {
  // The extension's address has dots of its own, so it is kept in one piece.
  const [address] = at.match(TACO_JOB) || [];
  const path = at.replace(address, '@').split('.').map((key) => (key === '@' ? address : key));
  const found = path.reduce((o, key) => o?.[key], message);
  assert.deepEqual(found, value, `the message does not say this at ${at}`);
}
const questions = run.filter((e) => e.type === 'ask' && !e.firm);
assert.deepEqual(ROUTE.map(([, from, to]) => [from, to]), questions.map((e) => [e.by, e.to]), 'the route');
for (const [round, from, to] of ROUTE) {
  if (from === 'contractor') assert.ok(normal[round - 1].cells[to], `${to} is asked in round ${round}`);
}
assert.equal(new Set(ROUTE.flatMap(([, from, to]) => [from, to])).size, 9, 'nine agents');

assert.equal(end('quiet').agents.plumbing.state, 'late');
assert.equal(end('quiet').settled.complete, false);

assert.equal(end('revised').revision, '5');
assert.ok(end('revised').log.filter((e) => e.old).length >= 1, 'an answer for the old drawing must be caught');
assert.ok(end('revised').settled.complete);

const canceled = end('canceled');
assert.ok(canceled.canceled.allStopped);
assert.ok(Object.keys(SUPPLIERS).some((id) => canceled.agents[id].state === 'stopped'), 'a supplier stops too');
assert.ok(Object.values(canceled.agents).every((a) => a.state !== 'asked'), 'nobody is still working');

console.log(`The recorded job (taco-agent ${SDK}) matches what the homepage says.`);
