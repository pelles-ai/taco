/**
 * The job the homepage tells, one entry for each stop of the scroll. The
 * figures come from the recording in job-runs.json; scripts/check-job.mjs
 * fails when they stop matching it.
 */
export const STEPS = [
  {
    title: 'A rooftop unit gets bigger.',
    text: 'The general contractor’s agent asks the mechanical contractor’s agent for a price.',
    total: 118900,
    who: '1 company',
  },
  {
    title: 'It needs more than a new unit.',
    text: 'It draws more power, weighs more, and sits above six sprinkler heads. Three more agents are asked.',
    total: 182700,
    who: '4 companies',
  },
  {
    title: 'Those answers change things too.',
    text: 'The new feeder heats the electrical room, so mechanical raises its price. And the ceiling has to open.',
    total: 206800,
    who: '5 companies',
  },
  {
    title: 'And so do these.',
    text: 'More cooling means a new drain. Four more sprinkler heads have to move.',
    total: 217500,
    who: '6 companies',
  },
  {
    title: 'The last piece.',
    text: 'The drain needs three holes in the slab. After that, nobody is left to ask.',
    total: 222900,
    who: '6 companies',
  },
  {
    title: 'Then six people say yes.',
    text: 'Each company’s price waits for one of its own people. Only now is the total firm.',
    total: 222900,
    who: 'Approved',
  },
];

/** Each trade's price, by the step in which it was given. */
export const PRICES = {
  mechanical: {1: 118900, 3: 133200},
  electrical: {2: 41000},
  structural: {2: 18600, 5: 24000},
  'fire-protection': {2: 4200, 4: 7000},
  architectural: {3: 9800},
  plumbing: {4: 7900},
};

/** What the agents say on the first screen. */
export const SAID = [
  {who: 'General contractor’s agent', text: 'Can you price a bigger unit?'},
  {who: 'Mechanical contractor’s agent', text: 'Yes. $118,900.'},
  {who: 'Electrician’s agent', text: 'It needs a new feeder. $41,000.'},
];

/** On a narrow or tall window the words stand under the scene, not beside it. home.css says the same. */
export const STACKED = '(max-width: 1000px), (max-aspect-ratio: 6/5)';
