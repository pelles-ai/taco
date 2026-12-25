/** ``home`` marks the ones a newcomer asks first; /how-it-works answers all of them. */
export default [
  {
    q: 'Is TACO a product I buy?',
    home: true,
    a: 'No. It is an open standard with a free Python SDK, under Apache 2.0. The spec, the code and every design decision are on GitHub.',
  },
  {
    q: 'Who runs it?',
    a: 'Pelles started TACO and maintains it today. Anyone can propose a change, and proposals are discussed in public.',
  },
  {
    q: 'Who uses it today?',
    home: true,
    a: 'It is new, and no outside company is listed yet. The first ones on it get to shape the vocabulary everyone else will use.',
  },
  {
    q: 'Which agents can it work with?',
    a: 'Any A2A agent can take a task and answer it. The construction fields travel in A2A’s own extension points, and an agent that doesn’t know them can ignore them. Rounds, limits and approvals need TACO on both sides.',
  },
  {
    q: 'How does it relate to A2A and MCP?',
    a: 'A2A carries messages between agents, like a jobsite radio. MCP gives one agent its tools, like a toolbox. TACO is the trade vocabulary the messages are written in. It uses A2A’s own extension points, so every TACO agent is a valid A2A agent.',
  },
  {
    q: 'Does it replace Procore, Autodesk Construction Cloud or Bluebeam?',
    home: true,
    a: 'No. They stay where they are. You can put a small agent in front of a tool so other agents can ask it for work.',
  },
  {
    q: 'Do I have to show how my agent works?',
    a: 'No. TACO describes what goes into a task and what comes out. How your agent prices a change is your business.',
  },
  {
    q: 'Does my agent need an AI model?',
    a: 'No. A rule, a spreadsheet or a person behind a screen works too, as long as it takes the task and sends the answer.',
  },
  {
    q: 'Is it ready for a live project?',
    home: true,
    a: 'Not on its own yet. TACO is before version 1.0, and jobs across companies are experimental. Try it next to your normal process, not instead of it.',
  },
];
