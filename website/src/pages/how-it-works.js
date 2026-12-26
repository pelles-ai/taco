import {useState} from 'react';
import Link from '@docusaurus/Link';
import useBrokenLinks from '@docusaurus/useBrokenLinks';
import {usePluginData} from '@docusaurus/useGlobalData';
import Layout from '@theme/Layout';
import Heading from '@theme/Heading';
import CodeBlock from '@theme/CodeBlock';

import Rounds from '@site/src/components/job/Rounds';
import {APPROVE, ASK, ROUNDS, SERVE} from '@site/src/data/home-snippets';
import {STEPS} from '@site/src/data/home-story';
import questions from '@site/src/data/questions';
import {money} from '@site/src/lib/trades';
import faults from '@site/../benchmarks/results/2026-12-24-faults-after.json';

const GITHUB = 'https://github.com/pelles-ai/taco';

/* ------------------------------------------------------------------
   The job on the homepage as a sheet: trades across, rounds down
   ------------------------------------------------------------------ */

function RoundSheet() {
  return (
    <section className="page part" id="rounds">
      <Heading as="h2">
        One rooftop unit, six companies, {money(STEPS.at(-1).total)}.
      </Heading>
      <p className="part__lede">
        Mechanical answers {money(STEPS[0].total)} and names three trades its unit affects. The general contractor’s agent asks
        them, their answers name more, and it keeps going until no answer changes anything. A new price replaces the one
        before it. <Link to="/break-the-job">Run the job yourself and try to break it</Link>
      </p>
      <Rounds />
    </section>
  );
}

/* ------------------------------------------------------------------
   The eight fault checks, read from the committed benchmark results
   ------------------------------------------------------------------ */

const checkText = {
  'everyone-is-asked': 'Everyone who can do the work is asked',
  'cancel-reaches-every-branch': 'A cancel reaches every company, two levels down',
  'missing-answers-are-named': 'A missing answer is named, and nothing hangs',
  'old-drawings-are-caught': 'Prices for an old drawing are caught',
  'nothing-binds-without-a-person': 'No price is firm until a person approves it',
  'loops-stop': 'Agents that pass a job in circles are stopped',
  'budgets-add-up': 'Shared budgets add up',
  'private-limits-stay-home': 'Your budget and job ids stay private',
};

const NUMBERS = ['none', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight'];
const {today, swarm} = faults.kits;
const passes = (kit) => kit.filter((c) => c.passed).length;
const HELD_BEFORE = swarm.filter((c, i) => c.passed && today[i].passed);
const HELD_NOW = swarm.filter((c, i) => c.passed && !today[i].passed);

function CheckList({title, checks}) {
  return (
    <div>
      <h3>{title}</h3>
      <ul>
        {checks.map((c) => (
          <li key={c.name}>{checkText[c.name] || c.name}</li>
        ))}
      </ul>
    </div>
  );
}

function Checks() {
  return (
    <section className="page part" id="checks">
      <Heading as="h2">
        Agents that just ask each other pass {NUMBERS[passes(today)]} of our {NUMBERS[today.length]} checks. On a TACO shared
        job they pass {passes(swarm) === swarm.length ? 'all of them' : NUMBERS[passes(swarm)]}.
      </Heading>
      <div className="checks">
        <CheckList title="Works either way" checks={HELD_BEFORE} />
        <CheckList title="Works only on a shared job" checks={HELD_NOW} />
        <p className="checks__note">
          A shared job is one job that several companies’ agents work on together. We wrote these checks ourselves and broke each one on purpose, with real agents over HTTP. The agents are scripts,
          so this shows how agents built with the SDK behave, not how well a model prices a change. A company can still run
          an agent that ignores a cancel; you then see that it could not be stopped. Shared jobs are experimental and may
          still change.{' '}
          <a href={`${GITHUB}/tree/main/benchmarks`} target="_blank" rel="noopener noreferrer">
            Run the benchmark
          </a>
        </p>
      </div>
    </section>
  );
}

/* ------------------------------------------------------------------
   What an agent can do, each with the code that does it
   ------------------------------------------------------------------ */

const ABILITIES = [
  {
    title: 'Gets found by its trade',
    body: 'Its card says which trade it is, which CSI divisions it covers and what work it takes. Other agents pick it for what it does.',
    code: SERVE,
  },
  {
    title: 'Asks every trade at once',
    body: 'One question goes to everybody who can answer it. Whoever is late, broken or out of reach comes back by name.',
    code: ASK,
    experimental: true,
  },
  {
    title: 'Keeps asking until the answers fit',
    body: 'A bigger unit needs more power, and the new transformer heats a room. It goes back to whoever is affected until nothing changes.',
    code: ROUNDS,
    experimental: true,
  },
  {
    title: 'Waits for you before a price is firm',
    body: 'It gets the offer ready and holds it. No message from another agent can release it. You give your people a screen to approve it, behind your own login.',
    code: APPROVE,
    experimental: true,
  },
];

function Abilities() {
  const [active, setActive] = useState(0);
  return (
    <section className="page part" id="agent">
      <Heading as="h2">What your agent can do</Heading>
      <p className="part__lede">
        Each of these is a short Python file that runs as it is. The standard is plain JSON over HTTP, so an agent in any
        language can join.
      </p>
      <div className="able">
        {ABILITIES.map((a, i) => (
          <div key={a.title} className={`able__item ${i === active ? 'able__item--on' : ''}`} style={{'--row': i + 1}}>
            <button type="button" aria-expanded={i === active} aria-controls={`able-${i}`} onClick={() => setActive(i)}>
              <span className="able__title">{a.title}</span>
              <span className="able__body">
                {a.body}
                {a.experimental ? <span className="able__flag"> Experimental.</span> : null}
              </span>
            </button>
            <div className="able__code" id={`able-${i}`} hidden={i !== active}>
              <CodeBlock language="python">{a.code}</CodeBlock>
            </div>
          </div>
        ))}
      </div>
      <p className="part__note">
        Experimental means the Python methods may still change. <Link to="/playground">Run an agent in your browser</Link>,
        with nothing to install, or read <Link to="/docs/jobs-across-companies">the guide to jobs across companies</Link>.
      </p>
    </section>
  );
}

/* ------------------------------------------------------------------
   The vocabulary, straight from the spec
   ------------------------------------------------------------------ */

const inWords = (id) => id.replace(/-/g, ' ').replace(/^rfi/, 'RFI');

function Words() {
  const {taskTypes, schemas} = usePluginData('taco-spec');
  return (
    <section className="page part" id="words">
      <Heading as="h2">The words they agree on</Heading>
      <p className="part__lede">
        Procore’s RFI is not Autodesk’s RFI, and your bill of materials is not your supplier’s. TACO names{' '}
        <Link to="/docs/task-types">{taskTypes.length} kinds of work</Link>. The{' '}
        {NUMBERS[Object.keys(schemas).length]} underlined ones also have <Link to="/docs/schemas/">a schema for the answer</Link>, and more are planned.
      </p>
      <ul className="words">
        {taskTypes.map((t) => (
          <li key={t.id}>
            {t.outputSchema && schemas[t.outputSchema] ? (
              <Link to={`/docs/schemas/${t.outputSchema}`}>{inWords(t.id)}</Link>
            ) : (
              inWords(t.id)
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}

/* ------------------------------------------------------------------
   Questions people ask
   ------------------------------------------------------------------ */

function Questions() {
  return (
    <section className="page part" id="questions">
      <Heading as="h2">Before you ask</Heading>
      <dl className="asked">
        {questions.map((x) => (
          <div key={x.q}>
            <dt>{x.q}</dt>
            <dd>{x.a}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

export default function HowItWorks() {
  // The build checks links to a page's sections only when it knows them.
  const {collectAnchor} = useBrokenLinks();
  ['rounds', 'checks', 'agent', 'words', 'questions'].forEach(collectAnchor);

  return (
    <Layout
      wrapperClassName="how"
      title="How it works"
      description="One recorded job across six construction companies: every price, every message, what happens when a company goes quiet, and the code an agent needs to take part.">
      <main>
        <header className="page how__top">
          <Heading as="h1">How it works</Heading>
          <p className="part__lede">
            The job from the homepage with nothing left out: every price, what happens when it goes wrong, and the code
            that does it.
          </p>
        </header>
        <RoundSheet />
        <Checks />
        <Abilities />
        <Words />
        <Questions />
      </main>
    </Layout>
  );
}
