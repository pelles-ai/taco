/**
 * Checks the recorded job behind the homepage (src/data/job-runs.json) and the
 * playback logic in src/lib/job.js: every sentence the page says about a run
 * has to be true of the recording. Run it after scripts/record-job.py.
 */
import assert from 'node:assert/strict';
import fs from 'node:fs';

const read = (path) => fs.readFileSync(new URL(path, import.meta.url), 'utf8');
const recorded = read('../src/data/job-runs.json');
// The site resolves this import with webpack; here the data goes in directly.
const source = read('../src/lib/job.js').replace(/^import recorded from .*$/m, `const recorded = ${recorded};`);
const {RUNS, SDK, TRADES, SUPPLIERS, duration, eventTime, stateAt} = await import(
  `data:text/javascript,${encodeURIComponent(source)}`
);
const wire = JSON.parse(read('../static/data/job-wire.json'));
const end = (run) => stateAt(RUNS[run], duration(RUNS[run]));

assert.deepEqual(Object.keys(RUNS).sort(), ['approve', 'canceled', 'quiet', 'reject', 'revised']);
assert.equal(wire.sdk, SDK, 'both files must come from the same recording');

for (const [name, run] of Object.entries(RUNS)) {
  assert.equal(stateAt(run, -1).companies, 0);
  let before = -1;
  for (const e of run) {
    assert.ok(e.t >= before, `${name}: events are out of order`);
    before = e.t;
    if (e.type === 'ask') assert.ok(wire.runs[name][e.id]?.request, `${name}: request ${e.id} has no message`);
    if (e.type === 'answer') assert.ok(wire.runs[name][e.id]?.response, `${name}: answer ${e.id} has no message`);
  }
}

const settled = stateAt(RUNS.approve, eventTime(RUNS.approve, 'settled'));
assert.equal(settled.companies, 6);
assert.equal(settled.round, 5, 'the hero tells the story in five rounds');
assert.equal(settled.cost, settled.settled.cost, 'the running total must end at the settled total');
assert.ok(settled.settled.complete);

const turn = stateAt(RUNS.approve, eventTime(RUNS.approve, 'your-turn'));
assert.equal(turn.agents.electrical.state, 'waiting');
for (const id of TRADES) if (id !== 'electrical') assert.equal(turn.agents[id].state, 'approved');
assert.ok(end('approve').bound.complete);
assert.ok(TRADES.every((id) => end('approve').agents[id].state === 'approved'));

assert.equal(end('reject').bound.complete, false);
assert.equal(end('reject').agents.electrical.state, 'rejected');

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
