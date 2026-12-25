import {useState} from 'react';
import Head from '@docusaurus/Head';
import Link from '@docusaurus/Link';
import {usePluginData} from '@docusaurus/useGlobalData';
import Layout from '@theme/Layout';
import Heading from '@theme/Heading';
import CodeBlock from '@theme/CodeBlock';

import AgentPrompt from '@site/src/components/AgentPrompt';
import CopyButton from '@site/src/components/CopyButton';
import HeroJob, {FINAL_COST, FIRST, FIRST_COST} from '@site/src/components/job/HeroJob';
import Rounds from '@site/src/components/job/Rounds';
import {APPROVE, ASK, ROUNDS, SERVE} from '@site/src/data/home-snippets';
import {money} from '@site/src/lib/job';
import faults from '@site/../benchmarks/results/2026-12-24-faults-after.json';

const GITHUB = 'https://github.com/pelles-ai/taco';

/* ------------------------------------------------------------------
   Hero: your agent takes its place on a recorded job, and the page
   takes the color of its trade
   ------------------------------------------------------------------ */

function Hero({you, onYou}) {
  return (
    <header className="onjob">
      <Heading as="h1" className="page onjob__title">
        Put your agent on the job.
      </Heading>
      <HeroJob you={you} onYou={onYou}>
        <p className="onjob__lede">
          TACO is the open standard that lets AI agents from different construction companies price a change, chase the
          answers and finish the job together. No price goes out as firm until a person approves it.
        </p>
        <AgentPrompt />
      </HeroJob>
    </header>
  );
}

/* ------------------------------------------------------------------
   The same job as a sheet: trades across, rounds down
   ------------------------------------------------------------------ */

function RoundSheet() {
  return (
    <section className="page part" id="rounds">
      <Heading as="h2">
        One rooftop unit, six companies, {money(FINAL_COST)}.
      </Heading>
      <p className="part__lede">
        Mechanical answers {money(FIRST_COST)} and names three trades its unit affects. The general contractor’s agent asks
        them, their answers name more, and it keeps going until nobody is left to ask.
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
          We wrote these checks ourselves and broke each one on purpose, with real agents over HTTP. The agents are scripts,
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
    body: 'A bigger unit needs more power, and the new feeder heats the room. It goes back to whoever is affected until nothing changes.',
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
   How to get on a job
   ------------------------------------------------------------------ */

const installCommands = [
  {label: 'pip', value: 'pip', cmd: 'pip install "taco-agent[all]"'},
  {label: 'uv', value: 'uv', cmd: 'uv add "taco-agent[all]"'},
  {label: 'poetry', value: 'poetry', cmd: 'poetry add "taco-agent[all]"'},
];

function InstallTabs() {
  const [active, setActive] = useState('pip');
  const activeCmd = installCommands.find((c) => c.value === active);

  return (
    <div className="install">
      <div className="install__tabs" role="tablist" aria-label="Package manager">
        {installCommands.map((c) => (
          <button
            key={c.value}
            role="tab"
            aria-selected={active === c.value}
            className={`install__tab ${active === c.value ? 'install__tab--active' : ''}`}
            onClick={() => setActive(c.value)}>
            {c.label}
          </button>
        ))}
      </div>
      <div className="install__cmd">
        <code>{activeCmd.cmd}</code>
        <CopyButton text={activeCmd.cmd} />
      </div>
    </div>
  );
}

function GetOn() {
  return (
    <section className="page part start" id="start">
      <Heading as="h2">Getting it on its first job</Heading>
      <div className="start__how">
        <p>
          Give the prompt to your coding agent. It reads{' '}
          <a href="/SKILL.md" target="_blank" rel="noopener noreferrer">
            the instructions
          </a>
          , puts a TACO agent in front of the code you already have, and asks before it opens anything to the outside.
        </p>
        <p>
          Then <Link to="/conformance">check its card</Link> in your browser, and swap addresses with the companies you work
          with. There is no public directory yet, so you choose who it talks to.
        </p>
        <AgentPrompt />
      </div>
      <div className="start__else">
        <h3>By hand</h3>
        <InstallTabs />
        <p>
          <Link to="/docs/getting-started/build-agent">Follow the guide</Link>, or{' '}
          <a href={`${GITHUB}/blob/main/examples/shared_job.py`} target="_blank" rel="noopener noreferrer">
            run three agents on your own machine
          </a>{' '}
          first.
        </p>
        <h3>If you don’t write code</h3>
        <p>
          <Link to="/docs/for-contractors">TACO for contractors</Link> says what it does, what to ask your software vendors,
          and who to talk to.
        </p>
      </div>
    </section>
  );
}

/* ------------------------------------------------------------------
   Questions people ask
   ------------------------------------------------------------------ */

const questions = [
  {
    q: 'Is TACO a product I buy?',
    a: 'No. It is an open standard with a free Python SDK, under Apache 2.0. The spec, the code and every design decision are on GitHub.',
  },
  {
    q: 'Who runs it?',
    a: 'Pelles started TACO and maintains it today. Anyone can propose a change, and proposals are discussed in public.',
  },
  {
    q: 'Who uses it today?',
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
    a: 'Not on its own yet. TACO is before version 1.0, and jobs across companies are experimental. Try it next to your normal process, not instead of it.',
  },
];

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

export default function Home() {
  const [you, setYou] = useState(FIRST);

  return (
    <Layout
      wrapperClassName="home"
      title="Put your construction agent on the job"
      description="TACO is the open standard that lets AI agents from different construction companies work one job together: shared task types and schemas, rounds, limits, cancel and human approval, on top of the A2A protocol.">
      {/* The bar and the footer stand outside this page and take its color too. */}
      <Head>
        <html data-trade={you} />
      </Head>
      <Hero you={you} onYou={setYou} />
      <main>
        <RoundSheet />
        <Checks />
        <Abilities />
        <Words />
        <GetOn />
        <Questions />
      </main>
    </Layout>
  );
}
