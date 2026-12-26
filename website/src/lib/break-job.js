/**
 * Break the job: the Python the page runs, what a visitor did to a run, as a
 * link, and what to tell them when it ends. Pure functions, checked by scripts/check-break-the-job.mjs.
 */
import {NAMES, money} from '@site/src/lib/trades';

/** What a company can be told to do. The agents are in static/data/break-the-job.py. */
export const BEHAVIORS = {
  silent: 'Goes silent',
  skips: 'Leaves something out',
  hides: 'Hides what it needs',
  argues: 'Argues with mechanical',
};
export const canDo = (trade, how) => Object.hasOwn(BEHAVIORS, how) && (how !== 'argues' || trade === 'electrical');

const TRADES = ['mechanical', 'electrical', 'structural', 'fire-protection', 'architectural', 'plumbing'];
/** The right total for each revision of the drawing, when every agent does its part. */
export const RIGHT = {4: 222900, 5: 226300};

/**
 * What was done to a job: `{do, to, t}`, with `do` one of the behaviors,
 * `normal`, `revise` or `cancel`, and `t` in seconds from the start.
 */
export function toQuery({acts, shared, deadline}) {
  const params = new URLSearchParams();
  if (acts.length) params.set('do', acts.map((a) => [a.do, a.to, a.t].filter((x) => x !== undefined).join('.')).join('~'));
  if (!shared) params.set('shared', 'off');
  if (!deadline) params.set('deadline', 'off');
  return params.toString();
}

/** Reads a link. Anything it does not know is left out. */
export function fromQuery(query) {
  const params = new URLSearchParams(query);
  const acts = [];
  for (const part of (params.get('do') || '').split('~').slice(0, 40)) {
    const [what, ...rest] = part.split('.');
    const whole = what === 'revise' || what === 'cancel';
    const to = whole ? undefined : rest.shift();
    const t = Number(rest.join('.') || 0);
    if (!Number.isFinite(t) || t < 0 || t > 120) continue;
    if (!whole && !(TRADES.includes(to) && (what === 'normal' || canDo(to, what)))) continue;
    acts.push(whole ? {do: what, t: Math.max(0.1, t)} : {do: what, to, t});
  }
  acts.sort((a, b) => a.t - b.t);
  return {acts, shared: params.get('shared') !== 'off', deadline: params.get('deadline') !== 'off'};
}

const MODULE = 'break_the_job';
const JOB = `__import__('sys').modules['${MODULE}'].job`;

/** Python that loads the job's file once and runs one job, reporting each event as JSON. */
export const program = (source, {shared, deadline, acts, pace = 1}) => `
import json, js, logging, sys, types
logging.getLogger("taco").setLevel(logging.CRITICAL)
if '${MODULE}' not in sys.modules:
    module = types.ModuleType('${MODULE}')
    sys.modules['${MODULE}'] = module
    exec(compile(json.loads(${JSON.stringify(JSON.stringify(source))}), 'break-the-job.py', 'exec'), module.__dict__)
module = sys.modules['${MODULE}']
module.job = module.Job(
    lambda event: js.postMessage(json.dumps(event)),
    shared=${shared ? 'True' : 'False'}, deadline=${deadline ? 'True' : 'False'}, pace=${pace},
)
${acts
  .filter((a) => !a.t && a.to && a.do !== 'normal')
  .map((a) => `module.job.behave('${a.to}', '${a.do}')\n`)
  .join('')}await module.job.run()
`;

/** Python that does something to the job while it runs. */
export const command = (act) => {
  if (act.do === 'revise') return `${JOB}.revise()`;
  if (act.do === 'cancel') return `await ${JOB}.cancel()`;
  return `${JOB}.behave(${JSON.stringify(act.to)}, ${act.do === 'normal' ? 'None' : JSON.stringify(act.do)})`;
};

/** Python that ends the job, also one that waits forever. */
export const halt = `${JOB}.stop()`;

const list = (names) => (names.length < 2 ? names.join('') : `${names.slice(0, -1).join(', ')} and ${names.at(-1)}`);
const companies = (n) => (n === 1 ? 'one company' : `${n} companies`);

/** What was done, in words. */
export function describe(acts) {
  const say = {
    silent: (n) => `${n} goes silent`,
    skips: (n) => `${n} leaves something out`,
    hides: (n) => `${n} hides what it needs`,
    argues: () => 'Electrical argues with mechanical',
    normal: (n) => `${n} does its part again`,
    revise: () => 'The drawing changes',
    cancel: () => 'The job is canceled',
  };
  return acts.map((a) => {
    const when = a.t ? `after ${Math.round(a.t * 10) / 10} seconds` : 'from the start';
    return `${say[a.do](NAMES[a.to])} ${when}`;
  });
}

/** Why an answer could not be used. */
export function whyNot(state, reason = '') {
  if (state === 'late') return 'never answered';
  if (state === 'out-of-date') return 'has no answer that fits the latest question';
  if (/leaves out/.test(reason)) return 'left something out';
  if (/does not say/.test(reason)) return 'did not say what it needs from others';
  return 'gave no usable answer';
}

/**
 * What the visitor should know now: `{title, text, tone}`, or null while the
 * job simply runs. `tone` is `held` when the job noticed, `broken` when it did
 * not, `stuck` when it never ends, `fine` when nothing went wrong.
 */
export function verdict(events) {
  const start = events.find((e) => e.type === 'start');
  if (!start) return null;
  const {shared, deadline} = start;
  const revised = events.some((e) => e.type === 'revision');
  const right = RIGHT[revised ? 5 : 4];
  const open = new Map();
  const quiet = new Set();
  for (const e of events) {
    if (e.type === 'ask') open.set(e.id, e.to);
    if (e.type === 'quiet') quiet.add(e.id);
    if (e.type === 'answer' || e.type === 'stopped') {
      open.delete(e.id);
      quiet.delete(e.id);
    }
  }
  const silent = [...new Set([...quiet].map((id) => NAMES[open.get(id)]))];
  const canceled = events.find((e) => e.type === 'cancel');
  if (canceled) {
    const done = events.find((e) => e.type === 'canceled');
    const after = events.slice(events.indexOf(canceled));
    if (shared) {
      if (!done) return null;
      const stopped = new Set(after.filter((e) => e.type === 'stopped').map((e) => e.to));
      const supplier = [...stopped].some((id) => id.endsWith('-supplier')) ? ', one of them a supplier the general contractor never deals with' : '';
      return done.all_stopped
        ? {tone: 'held', title: 'Everyone stopped.', text: `The cancel reached ${companies(stopped.size)} still working${supplier}, and word came back that everything stopped.`}
        : {tone: 'broken', title: 'Not everyone stopped.', text: 'The job was canceled and says that not every company confirmed it.'};
    }
    const n = new Set(after.filter((e) => e.type === 'answer').map((e) => e.to)).size;
    const still = silent.length ? ` ${list(silent)} still ${silent.length > 1 ? 'have' : 'has'} it open.` : '';
    return {
      tone: 'broken',
      title: 'Nobody told the others.',
      text: `The general contractor stopped.${n ? ` ${companies(n)[0].toUpperCase()}${companies(n).slice(1)} kept working and finished an answer nobody wants.` : ''}${still}`,
    };
  }
  const end = events.find((e) => e.type === 'settled');
  if (!end) {
    if (!silent.length || quiet.size < open.size) return null;
    if (!shared) return {tone: 'stuck', title: 'It is still waiting.', text: `${list(silent)} went silent, and a plain loop waits forever. Nothing says so. You can cancel it or start over.`};
    if (!deadline) return {tone: 'stuck', title: 'It is still waiting.', text: `${list(silent)} went silent, and you took the deadline away, so the job waits as long as it takes. Cancel it, or start over with a deadline.`};
    return null;
  }
  const total = money(end.cost);
  if (end.stopped === 'we-stopped-it') {
    return {tone: 'stuck', title: 'They would argue forever.', text: `Electrical and mechanical undid each other’s answer for ${end.rounds} rounds, until this page stopped them. A plain loop has no way to notice.`};
  }
  if (end.stopped === 'in-circles') {
    return {tone: 'held', title: 'It noticed the circle.', text: `Electrical and mechanical kept undoing each other’s answer. After ${end.rounds} rounds the job saw it was going in circles, stopped, and said that ${total} is not complete.`};
  }
  if (!end.complete) {
    const who = end.missing.map(([id, state, reason]) => `${NAMES[id]} ${whyNot(state, reason)}`);
    return {tone: 'held', title: 'It didn’t fool the job.', text: `${list(who)}. ${end.cost ? `So ${total} is marked incomplete, and nobody mistakes it for the price.` : 'So there is no price, and the job says so.'}`};
  }
  if (end.cost !== right) {
    const off = Math.abs(right - end.cost);
    const old = revised && end.cost === RIGHT[4] ? ' It is the price of the old drawing.' : '';
    return {tone: 'broken', title: 'You broke it.', text: `The job says it is finished at ${total}. The right price is ${money(right)}, so it is ${money(off)} ${end.cost < right ? 'short' : 'over'}, and nothing in the result tells you.${old}`};
  }
  if (revised && shared) {
    return {tone: 'held', title: 'It started again by itself.', text: `Every price from the old drawing was thrown out and asked for again. ${total} is right for the new one.`};
  }
  const tried = events.some((e) => e.type === 'behave' && e.how);
  if (tried) return {tone: 'fine', title: 'It made no difference.', text: `${total} is still right. Nothing you changed touched an answer the job needed. Try it earlier, or on another company.`};
  return {tone: 'fine', title: 'Everyone did their part.', text: `${total} is the right price, found in ${end.rounds} rounds. Now do it again and break something.`};
}
