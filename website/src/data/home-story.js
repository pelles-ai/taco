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
    text: 'The mechanical answer says so: more power, more weight, and a wider duct with six sprinkler heads in its way. So three more companies are asked.',
    total: 182700,
    who: '4 companies',
  },
  {
    title: 'Those answers change things too.',
    text: 'The new transformer heats the electrical room, so mechanical adds cooling and raises its price. And to strengthen the roof steel for the extra weight, the ceiling has to open.',
    total: 206800,
    who: '5 companies',
  },
  {
    title: 'And it isn’t over yet.',
    text: 'The added cooling needs a drain. The open ceiling means four more sprinkler heads have to move.',
    total: 217500,
    who: '6 companies',
  },
  {
    title: 'The last piece.',
    text: 'The drain needs holes through three floors, so the structural price goes up too. After that, no answer changes anything.',
    total: 222900,
    who: '6 companies',
  },
  {
    title: 'Then six people say yes.',
    text: 'So far these were only estimates. Now someone at each company approves their own price, and the general contractor has six firm prices for the change order.',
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
  {who: 'Electrician’s agent', text: 'It needs a transformer. $41,000.'},
];

/** On a narrow or tall window the words stand under the scene, not beside it. home.css says the same. */
export const STACKED = '(max-width: 1000px), (max-aspect-ratio: 6/5)';
