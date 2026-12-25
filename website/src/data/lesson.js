/**
 * The second half of the homepage: the same job again, slowly, to show what
 * an agent, MCP, A2A, TACO and a swarm are. The message and the route come
 * from the recording; scripts/check-job.mjs fails when they stop matching it.
 */

const JOB = 'request.params.metadata.https://taco.construction/extensions/x-swarm/v1.job';
const DATA = 'request.params.message.parts.0.data';
const ANSWER = 'response.result.artifacts.0.parts.0.data';

/** The recorded message the lesson reads: a run and the number of the question in it. */
export const MESSAGE = {run: 'quiet', id: 3};

/** Who decided how a line of the message is written. */
export const BY = {
  a2a: {name: 'A2A', says: 'the same in every industry'},
  taco: {name: 'TACO', says: 'the same for every construction company'},
  job: {name: 'This job', says: 'agreed between these agents, not part of TACO'},
};

/**
 * Lines of the question the contractor's agent sent to the electrician's, and
 * of the reply. `at` is where the line stands in the recorded message.
 */
export const ASKED = [
  {by: 'a2a', at: 'request.method', value: 'SendMessage', means: 'I have work for you.'},
  {by: 'taco', at: 'request.params.metadata.taskType', value: 'change-order-analysis', means: 'Price a change for me.'},
  {by: 'job', at: `${DATA}.change`, value: 'Replace RTU-2 with a larger unit', means: 'This is the change.'},
  {by: 'job', at: `${DATA}.needs.0`, value: {kind: 'circuit-load', amount: 84, unit: 'A'}, means: 'The new unit needs 84 amps.'},
  {by: 'taco', at: `${JOB}.basis`, value: {'M-201': '4'}, means: 'Work from drawing M-201, revision 4.'},
  {by: 'taco', at: `${JOB}.maxDepth`, value: 5, means: 'You can ask others, and they can ask others, up to five levels deep.'},
];

export const REPLIED = [
  {by: 'a2a', at: 'response.result.status.state', value: 'TASK_STATE_COMPLETED', means: 'The work is done.'},
  {by: 'taco', at: `${ANSWER}.totalCostImpact`, value: 41000, means: 'It costs $41,000.'},
  {by: 'taco', at: `${ANSWER}.lineItems.0.scheduleImpactDays`, value: 3, means: 'It adds three days.'},
  {
    by: 'job',
    at: `${ANSWER}.needs.0`,
    value: {trade: 'mechanical', kind: 'room-heat', amount: 5, unit: 'MBH'},
    means: 'The new transformer heats the electrical room. Mechanical has to cool it.',
    next: true,
  },
];

/** Every question of the job in the order it was asked: round, who asks, who is asked. */
export const ROUTE = [
  [1, 'contractor', 'mechanical'],
  [1, 'mechanical', 'air-unit-supplier'],
  [2, 'contractor', 'electrical'],
  [2, 'contractor', 'structural'],
  [2, 'contractor', 'fire-protection'],
  [2, 'electrical', 'switchgear-supplier'],
  [3, 'contractor', 'mechanical'],
  [3, 'contractor', 'architectural'],
  [4, 'contractor', 'fire-protection'],
  [4, 'contractor', 'plumbing'],
  [5, 'contractor', 'structural'],
];

/** What an electrician's agent could have on its belt. An example, not part of the recording. */
export const TOOLS = ['Price list', 'Panel schedule', 'Drawings'];

export const CHOICES = ['MCP', 'A2A', 'TACO', 'Swarm'];

export const QUIZ = [
  {
    q: 'The electrician’s agent looks up cable in its own price list.',
    a: 'MCP',
    why: 'The price list is one of its own tools, and MCP connects an agent to its tools.',
  },
  {
    q: 'The general contractor’s agent finds the electrician’s agent and sends it a question.',
    a: 'A2A',
    why: 'These are two agents at two companies. A2A carries the question there and the answer back.',
  },
  {
    q: 'Both agents know what work “change-order-analysis” asks for.',
    a: 'TACO',
    why: 'A2A delivers the words without knowing what they mean. TACO says what they mean in construction.',
  },
  {
    q: 'Fire protection is asked a second time, because the ceiling has to open.',
    a: 'Swarm',
    why: 'One company’s answer changed the question for another. That is a swarm at work.',
  },
];
