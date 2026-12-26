#!/usr/bin/env node
/**
 * Breaks the job of /break-the-job in every way the page offers, in Pyodide as
 * the page does, and checks what the page would say about each one.
 *
 *   node scripts/check-break-the-job.mjs path/to/taco_agent-*.whl   # a local build
 *   node scripts/check-break-the-job.mjs 0.11.0                     # a release on PyPI
 *
 * Needs the pyodide npm package, like check-playground.mjs. SHARD=0/4 runs a
 * quarter of the ways, so that four processes can share them.
 */
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {loadPyodide} from 'pyodide';
import {playgroundRequirements} from '../src/data/playground-presets.js';

const read = (file) => fs.readFileSync(new URL(file, import.meta.url), 'utf8');
// The site resolves its imports with webpack; here the text goes in directly.
const asUrl = (text) => `data:text/javascript;base64,${Buffer.from(text).toString('base64')}`;
const {command, fromQuery, halt, program, toQuery, verdict, RIGHT} = await import(
  asUrl(read('../src/lib/break-job.js').replace('@site/src/lib/trades', asUrl(read('../src/lib/trades.js'))))
);

const {roundsOf, stateAt} = await import(
  asUrl(read('../src/lib/job.js').replace(/^import recorded from .*$/m, 'const recorded = {};'))
);

// Links: what goes in comes out, and nothing else gets in.
const link = {acts: [{do: 'silent', to: 'plumbing', t: 0}, {do: 'revise', t: 4.1}, {do: 'normal', to: 'plumbing', t: 5}, {do: 'cancel', t: 9.2}], shared: false, deadline: true};
assert.deepEqual(fromQuery(toQuery(link)), link);
assert.deepEqual(fromQuery(''), {acts: [], shared: true, deadline: true});
assert.deepEqual(fromQuery('do=silent.nobody.1~argues.plumbing.1~explode~toString.plumbing.1~revise.-1~cancel.x~silent.plumbing.999').acts, []);

const target = process.argv[2];
if (!target) {
  console.error('Pass a taco-agent wheel or a released version.');
  process.exit(2);
}
const py = await loadPyodide();
await py.loadPackage('micropip', {messageCallback() {}});
let requirements = playgroundRequirements(target);
if (target.endsWith('.whl')) {
  const name = path.basename(target);
  py.FS.writeFile(`/tmp/${name}`, fs.readFileSync(target));
  requirements = [
    ...playgroundRequirements(null).filter((r) => !r.startsWith('taco-agent')),
    `taco-agent[server,client] @ emfs:/tmp/${name}`,
  ];
}
await py.runPythonAsync(`import micropip\nawait micropip.install(${JSON.stringify(requirements)}, verbose=False)`, {});
const source = read('../static/data/break-the-job.py');

/** Seconds of work are cut to a third. The rest is what the page does. */
const PACE = 0.33;
const run = async (code) => {
  const globals = py.runPython("dict(__name__='__main__')");
  await py.runPythonAsync(code, {globals});
};
const sleep = (seconds) => new Promise((resolve) => setTimeout(resolve, seconds * 1000));

/** One job, broken as a link would break it. */
async function play({acts = [], shared = true, deadline = true, wait = 10}) {
  const events = [];
  let started;
  const start = new Promise((resolve) => (started = resolve));
  globalThis.postMessage = (text) => {
    const event = JSON.parse(text);
    events.push(event);
    if (event.type === 'start') started();
  };
  let over = false;
  const job = run(program(source, {shared, deadline, acts, pace: PACE})).finally(() => (over = true));
  await Promise.race([start, job]);
  const zero = Date.now();
  const timers = acts.filter((a) => a.t).map(async (a) => {
    await sleep(a.t * PACE);
    if (!over) await run(command(a));
  });
  await Promise.race([job, sleep(wait)]);
  assert.ok(Date.now() - zero < wait * 1000 + 3000, 'the browser must stay responsive while a job runs');
  if (!over) await run(halt);
  await job;
  await Promise.all(timers);
  // A job that waited forever must not go on unseen and report into the next one.
  const left = await py.runPythonAsync('import asyncio\nlen(asyncio.all_tasks()) - 1');
  assert.equal(left, 0, `${left} tasks of this job are still running`);
  return events;
}

const on = (how, to, t = 0) => ({do: how, to, t});
const whole = (how, t) => ({do: how, t});
const CASES = [
  // name, what is done, what the page must say: tone, title, total
  ['nothing', {}, 'fine', /did their part/, 222900],
  ['nothing, plain loop', {shared: false}, 'fine', /did their part/, 222900],
  ['silent', {acts: [on('silent', 'plumbing')]}, 'held', /fool/, 209600],
  ['silent from the first question', {acts: [on('silent', 'mechanical')]}, 'held', /fool/, 0],
  ['silent, plain loop', {acts: [on('silent', 'plumbing')], shared: false}, 'stuck', /still waiting/],
  ['silent, no deadline', {acts: [on('silent', 'plumbing')], deadline: false}, 'stuck', /still waiting/],
  ['silent, then does its part', {acts: [on('silent', 'plumbing'), on('normal', 'plumbing', 3)]}, 'fine', /no difference/, 222900],
  ['silent too late', {acts: [on('silent', 'architectural', 11)]}, 'fine', /no difference/, 222900],
  ['skips', {acts: [on('skips', 'structural')]}, 'held', /fool/],
  ['skips, plain loop', {acts: [on('skips', 'structural')], shared: false}, 'broken', /broke it/, 217500],
  ['hides', {acts: [on('hides', 'electrical')]}, 'held', /fool/],
  ['hides, plain loop', {acts: [on('hides', 'electrical')], shared: false}, 'broken', /broke it/, 195300],
  ['argues', {acts: [on('argues', 'electrical')]}, 'held', /circle/],
  ['argues, plain loop', {acts: [on('argues', 'electrical')], shared: false}, 'stuck', /argue forever/],
  ['new drawing', {acts: [whole('revise', 4)]}, 'held', /started again/, 226300],
  ['new drawing, plain loop', {acts: [whole('revise', 4)], shared: false}, 'broken', /broke it/, 222900],
  ['cancel', {acts: [whole('cancel', 4)]}, 'held', /Everyone stopped/],
  ['cancel while a supplier works', {acts: [whole('cancel', 1.7)]}, 'held', /Everyone stopped/],
  ['cancel, plain loop', {acts: [whole('cancel', 4)], shared: false}, 'broken', /Nobody told/],
  ['silent and cancel, plain loop', {acts: [on('silent', 'structural'), whole('cancel', 6)], shared: false}, 'broken', /Nobody told/],
  ['silent and cancel, no deadline', {acts: [on('silent', 'structural'), whole('cancel', 7)], deadline: false}, 'held', /Everyone stopped/],
];
// Every company, every behavior, on a shared job: a finished total is a right total.
for (const to of ['mechanical', 'electrical', 'structural', 'fire-protection', 'architectural', 'plumbing']) {
  for (const how of ['silent', 'skips', 'hides']) CASES.push([`${to} ${how}`, {acts: [on(how, to)]}, 'held', /fool/]);
}

assert.deepEqual(
  JSON.parse(await py.runPythonAsync(`import json\nns = {"__name__": "check"}\nexec(json.loads(${JSON.stringify(JSON.stringify(source))}), ns)\njson.dumps(ns["RIGHT"])`)),
  RIGHT,
  'the page and the agents must agree on the right total',
);

const [part, parts] = (process.env.SHARD || '0/1').split('/').map(Number);
let failed = 0;
for (const [i, [name, how, tone, title, total]] of CASES.entries()) {
  if (i % parts !== part) continue;
  const events = await play(how);
  // What the page draws after every event, not only at the end.
  for (let n = 0; n <= events.length; n++) {
    verdict(events.slice(0, n));
    roundsOf(events.slice(0, n));
    stateAt(events.slice(0, n), Infinity);
  }
  if (name === 'new drawing, plain loop') {
    const {agents} = stateAt(events, Infinity);
    assert.ok(Object.values(agents).every((a) => a.state !== 'answered' || !a.cost), 'every price is for the old drawing');
    assert.ok(roundsOf(events).every((round) => round.old));
  }
  const said = verdict(events);
  const end = events.find((e) => e.type === 'settled');
  const ok = said && said.tone === tone && title.test(said.title) && (total === undefined || end?.cost === total);
  if (!ok) failed += 1;
  console.log(`${ok ? 'ok   ' : 'FAIL '} ${name}: ${said ? `${said.title} ${said.text}` : 'nothing to say'}${ok ? '' : `\n${events.map((e) => JSON.stringify(e)).join('\n')}`}`);
}
if (failed) {
  console.error(`\n${failed} ways to break the job do not end as the page says.`);
  process.exit(1);
}
console.log('\nEvery way to break the job ends as the page says.');
process.exit(0);
