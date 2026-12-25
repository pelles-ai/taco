/**
 * The recorded change-order job, as pure functions of time.
 *
 * src/data/job-runs.json holds the runs made by scripts/record-job.py with the
 * released SDK: one approved and one refused for each trade, and three that go
 * wrong. Everything on screen (the building, the round sheet,
 * the running total) is worked out from the events up to a moment, so playing,
 * scrubbing and jumping all show the same thing.
 */

import recorded from '@site/src/data/job-runs.json';

export const SDK = recorded.sdk;
export const RUNS = recorded.runs;

export const TRADES = [
  'mechanical',
  'electrical',
  'structural',
  'fire-protection',
  'architectural',
  'plumbing',
];
export const SUPPLIERS = {'air-unit-supplier': 'mechanical', 'switchgear-supplier': 'electrical'};

export const NAMES = {
  contractor: 'General contractor',
  mechanical: 'Mechanical',
  electrical: 'Electrical',
  structural: 'Structural',
  'fire-protection': 'Fire protection',
  architectural: 'Architectural',
  plumbing: 'Plumbing',
  'air-unit-supplier': 'Air unit supplier',
  'switchgear-supplier': 'Switchgear supplier',
};

const KINDS = {
  'circuit-load': (n) => `${n.amount} A more power`,
  'steel-load': (n) => `${n.amount.toLocaleString('en-US')} lb more weight`,
  'sprinkler-moves': (n) => `${n.amount} sprinkler heads in the way`,
  'room-heat': (n) => `${n.amount} MBH more heat`,
  'ceiling-removal': (n) => `${n.amount} SF of ceiling open`,
  'drain-flow': (n) => `a drain for ${n.amount} GPM`,
  'floor-cores': (n) => `${n.amount} holes in the slab`,
};

export const money = (n) => `$${Math.round(n).toLocaleString('en-US')}`;
export const needText = (n) => (KINDS[n.kind] ? KINDS[n.kind](n) : n.kind);
export const eventTime = (run, type) => run.find((e) => e.type === type)?.t ?? null;
export const duration = (run) => run[run.length - 1].t;

const list = (names) =>
  names.length < 2 ? names.join('') : `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`;

/**
 * What the agent of trade ``you`` is doing at time ``t``, told to its owner.
 * ``step`` changes when the sentence does.
 */
export function yourAgent(run, you, t) {
  let step = 'idle';
  let text = 'It is on the job, and nobody needs it yet.';
  let asked = 0;
  const known = new Set();
  const firm = new Set();
  /** Only what has not been said before. */
  const fresh = (words) => list([...new Set(words)].filter((w) => !known.has(w) && known.add(w)));
  for (const e of run) {
    if (e.t > t) break;
    if (e.type === 'ask' && e.by === you) {
      step = 'supplier';
      text = 'It asks its own supplier for a price. The contractor never sees who that is.';
    }
    if (e.type === 'settled' && step !== 'idle') {
      step = 'settled';
      text = 'Nothing is left to ask, so the contractor asks everyone for a firm price.';
    }
    if (e.type === 'bound') {
      step = e.complete ? 'done' : 'refused';
      text = e.complete
        ? `You approved. All six prices are firm: ${money(e.cost)}, each with the name of the person who approved it.`
        : 'You didn’t approve, so there is no firm price from you and no firm total.';
    }
    if (e.to !== you) continue;
    if (e.type === 'ask' && e.firm) firm.add(e.id);
    if (e.type === 'ask' && !e.firm) {
      asked += 1;
      const needs = fresh(e.needs.map(needText));
      step = `asked-${asked}`;
      text = needs
        ? `${asked > 1 ? 'It is asked again, because the job now also has' : 'It is asked to price'} ${needs}.`
        : 'It is asked first: what does the larger rooftop unit take?';
    }
    if (e.type === 'answer' && !firm.has(e.id)) {
      const next = fresh(e.needs.map((n) => NAMES[n.trade].toLowerCase()));
      step = `answered-${asked}`;
      text = `It answers ${money(e.cost)}${next ? `, and says this also touches ${next}` : ''}.`;
    }
    if (e.type === 'approved') {
      step = 'approved';
      text = 'You approved, so your price goes out as a firm offer with your name on it.';
    }
    if (e.type === 'waiting') {
      step = 'waiting';
      text = `Your firm price of ${money(e.cost)} is ready. It doesn’t go out until you approve it.`;
    }
  }
  return {step, text};
}

/**
 * The run as rounds: who was asked, why, and what came back. Rounds priced from
 * a drawing that was replaced later are marked ``old``.
 */
export function roundsOf(run) {
  const revised = eventTime(run, 'revision');
  const rounds = [];
  const cells = {};
  for (const e of run) {
    if (e.type === 'ask' && e.by === 'contractor' && !e.firm) {
      let round = rounds[rounds.length - 1];
      // Requests of one round leave together.
      if (!round || e.t - round.t > 0.2) {
        round = {t: e.t, old: revised !== null && e.t < revised, cells: {}};
        rounds.push(round);
      }
      cells[e.id] = {id: e.id, needs: e.needs, state: 'asked'};
      round.cells[e.to] = cells[e.id];
    }
    const cell = cells[e.id];
    if (!cell) continue;
    if (e.type === 'answer') Object.assign(cell, {state: 'answered', cost: e.cost, work: e.work});
    if (e.type === 'stopped') cell.state = 'stopped';
  }
  const settled = run.find((e) => e.type === 'settled');
  for (const [id, state] of settled?.missing ?? []) {
    const last = [...rounds].reverse().find((r) => r.cells[id]);
    if (last) last.cells[id].state = state;
  }
  rounds.forEach((round, i) => {
    round.cost = stateAt(run, i + 1 < rounds.length ? rounds[i + 1].t - 0.001 : (settled?.t ?? duration(run))).cost;
  });
  return rounds;
}

/** Everything that is true at time ``t`` of a run. */
export function stateAt(run, t) {
  const agents = {};
  for (const id of [...TRADES, ...Object.keys(SUPPLIERS)]) {
    agents[id] = {state: 'idle', work: [], cost: 0, since: 0};
  }
  const s = {
    agents,
    revision: '4',
    round: 0,
    asked: 0,
    settled: null,
    bound: null,
    canceled: null,
    yourTurn: false,
    log: [],
    parts: {}, // work id -> moment it was priced
    asks: {}, // open requests by id
  };
  const askedAt = {};
  const firm = {};
  let revisedAt = null;
  let lastRound = -1;

  for (const e of run) {
    if (e.t > t) break;
    const a = e.to ? agents[e.to] : null;
    switch (e.type) {
      case 'ask':
        s.asked += 1;
        askedAt[e.id] = e.t;
        firm[e.id] = e.firm;
        s.asks[e.id] = e;
        Object.assign(a, {state: 'asked', since: e.t, needs: e.needs});
        // Requests of one round leave together.
        if (e.by === 'contractor' && !e.firm && e.t - lastRound > 0.2) {
          s.round += 1;
          lastRound = e.t;
        }
        s.log.push(e);
        break;
      case 'answer': {
        delete s.asks[e.id];
        const old = revisedAt !== null && askedAt[e.id] < revisedAt;
        if (!(a.state === 'approved')) a.state = old ? 'old' : 'answered';
        Object.assign(a, {since: e.t, cost: e.cost, work: e.work});
        for (const [id] of e.work) s.parts[id] ??= e.t;
        s.log.push({...e, old, firm: firm[e.id]});
        break;
      }
      case 'waiting':
        Object.assign(a, {state: 'waiting', since: e.t, person: e.person});
        break;
      case 'approved':
        Object.assign(a, {state: 'approved', since: e.t, person: e.person});
        s.yourTurn = false;
        s.log.push(e);
        break;
      case 'rejected':
        Object.assign(a, {state: 'rejected', since: e.t, person: e.person});
        s.yourTurn = false;
        s.log.push(e);
        break;
      case 'your-turn':
        s.yourTurn = true;
        break;
      case 'stopped':
        delete s.asks[e.id];
        Object.assign(a, {state: a.state === 'late' ? 'late' : 'stopped', since: e.t});
        s.log.push(e);
        break;
      case 'revision':
        s.revision = e.revision;
        revisedAt = e.t;
        for (const id of TRADES) if (agents[id].state === 'answered') agents[id].state = 'old';
        s.log.push(e);
        break;
      case 'cancel':
        s.log.push(e);
        break;
      case 'canceled':
        s.canceled = e;
        break;
      case 'settled':
        s.settled = e;
        for (const [id, state] of e.missing) agents[id].state = state;
        s.log.push(e);
        break;
      case 'bound':
        s.bound = e;
        s.log.push(e);
        break;
      default:
    }
  }
  s.cost = TRADES.reduce((sum, id) => sum + agents[id].cost, 0);
  s.companies = TRADES.filter((id) => agents[id].state !== 'idle').length;
  return s;
}
