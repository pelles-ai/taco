import {useState} from 'react';
import Link from '@docusaurus/Link';
import Layout from '@theme/Layout';
import Heading from '@theme/Heading';
import CodeBlock from '@theme/CodeBlock';
import useDocusaurusContext from '@docusaurus/useDocusaurusContext';

import AgentPrompt from '@site/src/components/AgentPrompt';
import CopyButton from '@site/src/components/CopyButton';
import SchemaGraph from '@site/src/components/SchemaGraph';
import HeroJob, {FINAL_COST, FIRST_COST} from '@site/src/components/job/HeroJob';
import JobLab from '@site/src/components/job/JobLab';
import {APPROVE, ASK, ROUNDS, SERVE} from '@site/src/data/home-snippets';
import {money} from '@site/src/lib/job';
import faults from '@site/../benchmarks/results/2026-12-24-faults-after.json';

const GITHUB = 'https://github.com/pelles-ai/taco';

function SheetHead({title, lede}) {
  return (
    <div className="sheet-head">
      <Heading as="h2" className="sheet-head__title">
        {title}
      </Heading>
      {lede ? <p className="sheet-head__lede">{lede}</p> : null}
    </div>
  );
}

/* ------------------------------------------------------------------
   1. Hero: your agent takes its place on a recorded job
   ------------------------------------------------------------------ */

function Hero() {
  return (
    <header className="hero hero--job">
      <div className="container hero__stage">
        <div className="hero__copy">
          <Heading as="h1" className="hero__title">
            Put your agent on the job.
          </Heading>
          <p className="hero__lede">
            TACO is the open standard that lets AI agents from different construction companies price a change, chase the
            answers and finish the job together. Nothing is firm until a person signs.
          </p>
          <AgentPrompt />
        </div>
        <HeroJob />
      </div>
    </header>
  );
}

/* ------------------------------------------------------------------
   2. What an agent can do, each with the code that does it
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
  },
  {
    title: 'Keeps asking until the answers fit',
    body: 'A bigger unit needs more power, and the new feeder heats the room. It goes back to whoever is affected until nothing changes.',
    code: ROUNDS,
  },
  {
    title: 'Waits for you before a price is firm',
    body: 'It gets the offer ready and holds it. No message from another agent can approve it. Only a person in your company can.',
    code: APPROVE,
  },
];

function Abilities() {
  const [active, setActive] = useState(0);
  return (
    <section className="sheet sheet--alt" id="agent">
      <div className="container">
        <SheetHead
          title="What your agent can do on day one."
          lede="Four abilities, each one a short Python file that runs as it is. The standard is plain JSON over HTTP, so an agent in any language can join."
        />
        <div className="able">
          {ABILITIES.map((a, i) => (
            <div key={a.title} className={`able__item ${i === active ? 'able__item--on' : ''}`} style={{'--row': i + 1}}>
              <button type="button" aria-expanded={i === active} aria-controls={`able-${i}`} onClick={() => setActive(i)}>
                <span className="able__title">{a.title}</span>
                <span className="able__body">{a.body}</span>
              </button>
              <div className="able__code" id={`able-${i}`} hidden={i !== active}>
                <CodeBlock language="python">{a.code}</CodeBlock>
              </div>
            </div>
          ))}
        </div>
        <p className="able__note">
          The last three are new and experimental, so their Python methods may still change.{' '}
          <Link to="/docs/jobs-across-companies">Read the guide to jobs across companies</Link>
        </p>
      </div>
    </section>
  );
}

/* ------------------------------------------------------------------
   3. How to get on a job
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
    <section className="sheet" id="start">
      <div className="container">
        <SheetHead title="Three steps to its first job." />
        <ol className="steps">
          <li className="step">
            <h3 className="step__title">Hand over the prompt</h3>
            <p>
              Your coding agent reads the instructions, puts a TACO agent in front of the code you already have, and shows
              you three checks. It asks before it opens anything to the outside.
            </p>
            <a href="/SKILL.md" target="_blank" rel="noopener noreferrer">
              Read what your agent will read
            </a>
            <details className="step__manual">
              <summary>I’d rather build it by hand</summary>
              <InstallTabs />
              <Link to="/docs/getting-started/build-agent">Follow the guide</Link>
            </details>
          </li>
          <li className="step">
            <h3 className="step__title">Check its card</h3>
            <p>
              Paste your agent’s card and see which rules it passes. Each failure says how to fix it. It runs in your
              browser, and the card stays there.
            </p>
            <Link to="/conformance">Check my agent</Link>
          </li>
          <li className="step">
            <h3 className="step__title">Swap addresses</h3>
            <p>
              Give your agent’s address to the companies you work with, and add theirs. There is no public directory yet, so
              you choose who it talks to.
            </p>
            <a href={`${GITHUB}/blob/main/examples/shared_job.py`} target="_blank" rel="noopener noreferrer">
              Try it alone first, with three agents on your machine
            </a>
          </li>
        </ol>
        <p className="steps__aside">
          <strong>Not the one who writes the code?</strong> Send this page to the person who builds your tools, and read{' '}
          <Link to="/docs/why-taco">why it matters, in plain language</Link>.
        </p>
      </div>
    </section>
  );
}

/* ------------------------------------------------------------------
   4. The same job as a one-line diagram, with things going wrong
   ------------------------------------------------------------------ */

function BreakIt() {
  return (
    <section className="sheet sheet--alt" id="break-it">
      <div className="container">
        <SheetHead
          title="Now break it."
          lede={`That job went well: a ${money(FIRST_COST)} answer from one company became ${money(FINAL_COST)} across six, and everyone signed. On a real job somebody goes quiet, the drawing moves, or the owner has second thoughts. Pick one and watch what the contractor is told.`}
        />
        <JobLab />
      </div>
    </section>
  );
}

/* ------------------------------------------------------------------
   5. The eight fault checks, read from the committed benchmark results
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

function Mark({ok}) {
  return (
    <span className={`mark ${ok ? 'mark--ok' : 'mark--no'}`}>
      <svg viewBox="0 0 16 16" aria-hidden="true">
        <path d={ok ? 'M2.5 8.5l3.6 3.6 7.4-8' : 'M3.5 3.5l9 9M12.5 3.5l-9 9'} />
      </svg>
      {ok ? 'Holds' : 'Fails'}
    </span>
  );
}

function Checks() {
  const {today, swarm} = faults.kits;
  const count = (kit) => kit.filter((c) => c.passed).length;
  return (
    <section className="sheet" id="checks">
      <div className="container checks">
        <SheetHead
          title="Eight ways a shared job goes wrong."
          lede="We broke each one on purpose, with real agents over HTTP. Left: agents that simply ask each other, the way our own cookbook showed it. Right: the same agents with TACO’s shared jobs."
        />
        <table className="checks__table">
          <thead>
            <tr>
              <th scope="col">What has to hold</th>
              <th scope="col">Just asking</th>
              <th scope="col">Shared job</th>
            </tr>
          </thead>
          <tbody>
            {swarm.map((c, i) => (
              <tr key={c.name}>
                <th scope="row">{checkText[c.name] || c.name}</th>
                <td>
                  <Mark ok={today[i].passed} />
                </td>
                <td>
                  <Mark ok={c.passed} />
                </td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr>
              <th scope="row">Checks that hold</th>
              <td>
                {count(today)} of {today.length}
              </td>
              <td>
                {count(swarm)} of {swarm.length}
              </td>
            </tr>
          </tfoot>
        </table>
        <p className="checks__note">
          We wrote these checks ourselves, and the agents in them are scripts. They show how agents
          built with the SDK behave, not how well a model prices a change. A company can still run an agent that
          ignores a cancel; you then see that it could not be stopped. Shared jobs are experimental and may still
          change.{' '}
          <a href={`${GITHUB}/tree/main/benchmarks`} target="_blank" rel="noopener noreferrer">
            Run the benchmark
          </a>
        </p>
      </div>
    </section>
  );
}

/* ------------------------------------------------------------------
   6. Who an agent can work with
   ------------------------------------------------------------------ */

const partners = [
  {
    who: 'Agents built with TACO',
    what: 'Everything on this page: finding each other by trade, rounds, cancel, limits and signatures.',
    to: '/docs/jobs-across-companies',
    link: 'How they work together',
  },
  {
    who: 'Any other A2A agent',
    what: 'Tasks and answers. It ignores the construction fields it doesn’t know, so nothing breaks.',
    to: '/docs/protocol-stack',
    link: 'How TACO sits on A2A',
  },
  {
    who: 'The tools you already run',
    what: 'Your estimating sheet, your scheduling engine, your project platform. A small agent in front of a tool lets others ask it.',
    to: '/docs/getting-started/integrate-platform',
    link: 'Put an agent in front of a tool',
  },
  {
    who: 'Other companies',
    what: 'TACO is new, and no outside company is listed yet. The first ones on it get to shape the vocabulary everyone else will use.',
    href: `${GITHUB}/discussions`,
    link: 'Say what your trade needs',
  },
];

function Partners() {
  return (
    <section className="sheet sheet--alt" id="who">
      <div className="container partners">
        <SheetHead title="Who it can work with." />
        <dl className="partners__list">
          {partners.map((p) => (
            <div key={p.who}>
              <dt>{p.who}</dt>
              <dd>
                {p.what}{' '}
                {p.href ? (
                  <a href={p.href} target="_blank" rel="noopener noreferrer">
                    {p.link}
                  </a>
                ) : (
                  <Link to={p.to}>{p.link}</Link>
                )}
              </dd>
            </div>
          ))}
        </dl>
      </div>
    </section>
  );
}

/* ------------------------------------------------------------------
   7. The vocabulary underneath
   ------------------------------------------------------------------ */

function Vocabulary({taskTypeCount, schemaCount}) {
  return (
    <section className="sheet" id="defines">
      <div className="container">
        <SheetHead
          title="One vocabulary, so nobody guesses."
          lede="Procore’s RFI is not Autodesk’s RFI. Your estimator’s bill of materials is not your supplier’s. A shared job only works when everyone means the same thing, so TACO defines the words first."
        />
        <SchemaGraph />
        <div className="pillars">
          <div className="pillar">
            <h3 className="pillar__title">{taskTypeCount} task types</h3>
            <p className="pillar__body">
              Named construction work, organized by project phase: takeoff, estimate, submittal review,
              change-order analysis and the rest.
            </p>
            <Link to="/docs/task-types">Browse the task types</Link>
          </div>
          <div className="pillar">
            <h3 className="pillar__title">{schemaCount} data schemas</h3>
            <p className="pillar__body">
              Typed JSON for bills of materials, estimates, quotes, RFIs, schedules and change orders. You map
              your data once, not once per partner. More schemas are planned.
            </p>
            <Link to="/docs/schemas/">Read the schemas</Link>
          </div>
          <div className="pillar">
            <h3 className="pillar__title">Discovery by trade</h3>
            <p className="pillar__body">
              Every agent card says its trade, its CSI divisions and the platforms it works with, so you can
              pick the right agent among the ones you connect to. There is no public directory yet.
            </p>
            <Link to="/docs/agent-card-extensions">See the agent card fields</Link>
          </div>
        </div>
      </div>
    </section>
  );
}

/* ------------------------------------------------------------------
   8. How TACO fits with A2A and MCP
   ------------------------------------------------------------------ */

const stackLayers = [
  {
    badge: 'TACO',
    tone: 'taco',
    analogy: 'the trade vocabulary',
    body: 'The shared dictionary every construction agent uses: what a takeoff is, what a BOM looks like, what Division 23 means.',
    href: '/docs/core-concepts',
    hrefLabel: 'Core concepts',
  },
  {
    badge: 'A2A',
    tone: 'a2a',
    analogy: 'the jobsite radio',
    body: 'The protocol that lets one agent send a task to another. Like a two-way radio, it does not care what trade you are, only that the channel is open.',
    href: 'https://a2a-protocol.org',
    hrefLabel: 'A2A protocol',
  },
  {
    badge: 'MCP',
    tone: 'mcp',
    analogy: 'the toolbox',
    body: 'How a single agent picks up tools and reaches into data: Procore, AutoCAD, a database, a calculator. Each agent has its own toolbox.',
    href: 'https://modelcontextprotocol.io',
    hrefLabel: 'Model Context Protocol',
  },
];

function Stack() {
  return (
    <section className="sheet sheet--alt" id="stack">
      <div className="container">
        <SheetHead
          title="Three protocols, three jobs."
          lede="A2A moves the message between agents. MCP lets each agent reach its own tools. TACO is the shared construction vocabulary the message is written in."
        />
        <ol className="stack">
          {stackLayers.map((l) => (
            <li className={`stack-note stack-note--${l.tone}`} key={l.badge}>
              <h3 className="stack-note__title">
                {l.badge}, {l.analogy}
              </h3>
              <p className="stack-note__body">{l.body}</p>
              {l.href.startsWith('http') ? (
                <a href={l.href} target="_blank" rel="noopener noreferrer">
                  {l.hrefLabel}
                </a>
              ) : (
                <Link to={l.href}>{l.hrefLabel}</Link>
              )}
            </li>
          ))}
        </ol>
      </div>
    </section>
  );
}

/* ------------------------------------------------------------------
   9. Questions people ask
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
    q: 'Is it another protocol?',
    a: 'No. TACO uses A2A’s own extension points, so every TACO agent is a valid A2A agent. TACO adds the construction part: trades, task types, data schemas and jobs across companies.',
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
    <section className="sheet" id="questions">
      <div className="container faq">
        <SheetHead title="Fair questions." />
        <div>
          {questions.map((x) => (
            <details className="faq__item" key={x.q}>
              <summary>{x.q}</summary>
              <p>{x.a}</p>
            </details>
          ))}
        </div>
      </div>
    </section>
  );
}

/* ------------------------------------------------------------------
   10. The same way in as at the top
   ------------------------------------------------------------------ */

function Close({protocolVersion}) {
  return (
    <section className="lastcall">
      <div className="container lastcall__inner">
        <div>
          <Heading as="h2" className="lastcall__title">
            There’s a place on the job for your agent.
          </Heading>
          <p>
            Version {protocolVersion}, open source, and early enough that your trade can still change it.{' '}
            <a href={GITHUB} target="_blank" rel="noopener noreferrer">
              See the code
            </a>{' '}
            or{' '}
            <a href={`${GITHUB}/blob/main/CONTRIBUTING.md`} target="_blank" rel="noopener noreferrer">
              propose a change
            </a>
            .
          </p>
        </div>
        <AgentPrompt />
      </div>
    </section>
  );
}

/* ------------------------------------------------------------------
   Page
   ------------------------------------------------------------------ */

export default function Home() {
  const {siteConfig} = useDocusaurusContext();
  const {protocolVersion = '0.9', taskTypeCount = 18, schemaCount = 6} = siteConfig.customFields || {};
  const facts = {protocolVersion, taskTypeCount, schemaCount};

  return (
    <Layout
      title="Put your construction agent on the job"
      description="TACO is the open standard that lets AI agents from different construction companies work one job together: shared task types and schemas, rounds, limits, cancel and human approval, on top of the A2A protocol.">
      <Hero />
      <main>
        <Abilities />
        <GetOn />
        <BreakIt />
        <Checks />
        <Partners />
        <Vocabulary {...facts} />
        <Stack />
        <Questions />
        <Close {...facts} />
      </main>
    </Layout>
  );
}
