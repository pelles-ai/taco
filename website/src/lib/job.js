/**
 * The recorded change-order job, as pure functions of time.
 *
 * src/data/job-runs.json holds the runs made by scripts/record-job.py with the
 * released SDK: one where every price is approved and three that go wrong.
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

const KINDS = {
  'circuit-load': (n) => `${n.amount} A more power`,
  'steel-load': (n) => `${n.amount.toLocaleString('en-US')} lb more weight`,
  'sprinkler-moves': (n) => `${n.amount} sprinkler heads in the way`,
  'room-heat': (n) => `${n.amount} MBH more heat`,
  'ceiling-removal': (n) => `${n.amount} SF of ceiling open`,
  'condensate-drain': () => 'a drain for the cooling unit',
  'floor-cores': (n) => `${n.amount} floors to drill through`,
};

export const needText = (n) => (KINDS[n.kind] ? KINDS[n.kind](n) : n.kind);
export const eventTime = (run, type) => run.find((e) => e.type === type)?.t ?? null;
export const duration = (run) => run[run.length - 1].t;

/**
 * The run as rounds: who was asked, why, and what came back. Rounds priced from
 * a drawing that was replaced later are marked ``old``.
 */
export function roundsOf(run) {
  const revised = eventTime(run, 'revision');
  const newest = run.findLast((e) => e.type === 'revision')?.revision;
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
    if (e.type === 'answer') {
      Object.assign(cell, {state: 'answered', cost: e.cost, work: e.work});
      // An answer that names its drawing decides for itself, however late it was asked.
      if (e.revision && e.t > revised && revised !== null && e.revision !== newest) cell.old = true;
    }
    if (e.type === 'stopped') cell.state = 'stopped';
  }
  const settled = run.find((e) => e.type === 'settled');
  for (const [id, state] of settled?.missing ?? []) {
    const last = [...rounds].reverse().find((r) => r.cells[id]);
    if (last) last.cells[id].state = state;
  }
  rounds.forEach((round, i) => {
    round.old ||= Object.values(round.cells).some((c) => c.old);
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
        const old = revisedAt !== null && (e.revision ? e.revision !== s.revision : askedAt[e.id] < revisedAt);
        if (!(a.state === 'approved')) a.state = old ? 'old' : 'answered';
        Object.assign(a, {since: e.t, cost: e.cost, work: e.work});
        for (const [id] of e.work ?? []) s.parts[id] ??= e.t;
        s.log.push({...e, old, firm: firm[e.id]});
        break;
      }
      case 'quiet':
        Object.assign(a, {state: 'quiet', since: e.t});
        break;
      case 'waiting':
        Object.assign(a, {state: 'waiting', since: e.t, person: e.person});
        break;
      case 'approved':
        Object.assign(a, {state: 'approved', since: e.t, person: e.person});
        s.log.push(e);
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
