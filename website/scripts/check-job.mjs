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
const {RUNS, SDK, TRADES, SUPPLIERS, duration, eventTime, roundsOf, stateAt, yourAgent} = await import(
  `data:text/javascript,${encodeURIComponent(source)}`
);
/** The runs where the page lets you open a message. */
const OPENED = ['quiet', 'revised', 'canceled'];
const wires = Object.fromEntries(
  OPENED.map((name) => [name, JSON.parse(read(`../static/data/job-wire/${name}.json`))]),
);
const end = (run) => stateAt(RUNS[run], duration(RUNS[run]));

const wanted = [...OPENED, ...TRADES.flatMap((id) => [`approve-${id}`, `reject-${id}`])];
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

// The hero: your agent can take any trade's place, and the job must go the same way.
for (const you of TRADES) {
  const run = RUNS[`approve-${you}`];
  const settled = stateAt(run, eventTime(run, 'settled'));
  assert.equal(settled.companies, 6);
  assert.equal(settled.round, 5, 'the hero tells the story in five rounds');
  assert.equal(settled.cost, settled.settled.cost, 'the running total must end at the settled total');
  assert.equal(settled.cost, end('approve-mechanical').cost, 'every recording must end at the same price');
  assert.ok(settled.settled.complete);

  const turn = stateAt(run, eventTime(run, 'your-turn'));
  assert.equal(turn.agents[you].state, 'waiting');
  for (const id of TRADES) if (id !== you) assert.equal(turn.agents[id].state, 'approved');
  const mine = yourAgent(run, you, eventTime(run, 'your-turn'));
  assert.equal(mine.step, 'waiting');
  const price = turn.agents[you].cost.toLocaleString('en-US');
  assert.ok(mine.text.includes(`$${price}`), 'the price to approve must be the one on the button');

  const last = end(`approve-${you}`);
  assert.ok(last.bound.complete);
  assert.ok(TRADES.every((id) => last.agents[id].state === 'approved'));
  assert.equal(last.cost, last.bound.cost);
  assert.equal(yourAgent(run, you, duration(run)).step, 'done');

  const refused = RUNS[`reject-${you}`];
  assert.equal(end(`reject-${you}`).bound.complete, false);
  assert.equal(end(`reject-${you}`).agents[you].state, 'rejected');
  assert.equal(yourAgent(refused, you, duration(refused)).step, 'refused');
  // The picture must not jump when the visitor decides.
  assert.ok(Math.abs(eventTime(refused, 'your-turn') - eventTime(run, 'your-turn')) < 0.6);

  for (let t = -1; t < duration(run); t += 0.05) {
    const {text} = yourAgent(run, you, t);
    assert.ok(text && !/undefined|NaN|null/.test(text), text);
  }
}
assert.equal(yourAgent(RUNS['approve-plumbing'], 'plumbing', 1).step, 'idle', 'plumbing is needed only later');
assert.equal(yourAgent(RUNS['approve-mechanical'], 'mechanical', 0.5).step, 'supplier');

// The round sheet: the same story, laid out by round.
const sheet = (run) => roundsOf(RUNS[run]);
const asked = (round) => TRADES.filter((id) => round.cells[id]);
const normal = sheet('approve-mechanical');
assert.equal(normal.length, 5);
assert.deepEqual(asked(normal[0]), ['mechanical'], 'mechanical is asked first, and alone');
assert.equal(asked(normal[1]).length, 3, 'its answer names three trades');
for (const name of ['approve-mechanical', 'quiet', 'revised']) {
  const rounds = sheet(name);
  assert.equal(rounds.at(-1).cost, end(name).settled.cost, `${name}: the last total must be the settled one`);
}
assert.ok(normal.every((r) => !r.old && asked(r).every((id) => r.cells[id].state === 'answered')));
assert.equal(TRADES.filter((id) => end('approve-mechanical').agents[id].state === 'approved').length, 6);
assert.equal(sheet('quiet').at(-1).cells.plumbing.state, 'late');
const before = sheet('revised').filter((r) => r.old);
const after = sheet('revised').filter((r) => !r.old);
assert.equal(before.length, 2, 'revision 5 comes out during round 2');
for (const id of before.flatMap(asked)) assert.ok(after.some((r) => r.cells[id]), `${id} is asked again for revision 5`);
assert.ok(asked(sheet('canceled').at(-1)).some((id) => sheet('canceled').at(-1).cells[id].state === 'stopped'));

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
