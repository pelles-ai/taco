/**
 * The recorded change-order job, as pure functions of time.
 *
 * src/data/job-runs.json holds five runs made by scripts/record-job.py with
 * the released SDK. Everything on screen (the building, the one-line diagram,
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
  'sprinkler-moves': (n) => `${n.amount} heads in the way`,
  'room-heat': (n) => `${n.amount} MBH more heat`,
  'ceiling-removal': (n) => `${n.amount} SF of ceiling open`,
  'drain-flow': (n) => `a drain for ${n.amount} GPM`,
  'floor-cores': (n) => `${n.amount} holes in the slab`,
};

export const money = (n) => `$${Math.round(n).toLocaleString('en-US')}`;
export const needText = (n) => (KINDS[n.kind] ? KINDS[n.kind](n) : n.kind);
export const eventTime = (run, type) => run.find((e) => e.type === type)?.t ?? null;
export const duration = (run) => run[run.length - 1].t;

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
