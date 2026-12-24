import {useState} from 'react';
import Link from '@docusaurus/Link';
import Layout from '@theme/Layout';
import Heading from '@theme/Heading';
import CodeBlock from '@theme/CodeBlock';
import Tabs from '@theme/Tabs';
import TabItem from '@theme/TabItem';
import useDocusaurusContext from '@docusaurus/useDocusaurusContext';

import CopyButton from '@site/src/components/CopyButton';
import SchemaGraph from '@site/src/components/SchemaGraph';
import HeroJob, {FINAL_COST, FIRST_COST} from '@site/src/components/job/HeroJob';
import JobLab from '@site/src/components/job/JobLab';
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
   1. Hero: a drawing sheet with a job running on it
   ------------------------------------------------------------------ */

function Hero() {
  return (
    <header className="hero hero--job">
      <div className="container hero__stage">
        <div className="hero__copy">
          <Heading as="h1" className="hero__title">
            One change. Every trade answers.
          </Heading>
          <p className="hero__lede">
            TACO is the open standard that lets AI agents from different
            companies work a construction job together. They ask each other,
            price the change, and stop when a person says stop.
          </p>
          <div className="hero__actions">
            <Link className="btn btn--primary" to="/docs/getting-started/build-agent">
              Build your first agent
            </Link>
            <a className="btn btn--ghost" href="#break-it">
              Break this job
            </a>
          </div>
          <div className="hero__install">
            <code>pip install "taco-agent[all]"</code>
            <CopyButton text='pip install "taco-agent[all]"' />
          </div>
        </div>
        <HeroJob />
      </div>
    </header>
  );
}

/* ------------------------------------------------------------------
   2. The same job as a one-line diagram, with things going wrong
   ------------------------------------------------------------------ */

function BreakIt() {
  return (
    <section className="sheet sheet--alt" id="break-it">
      <div className="container">
        <SheetHead
          title="Now break it."
          lede={`The change looked like ${money(FIRST_COST)} for one company. It was ${money(FINAL_COST)} for six. On a real job somebody also goes quiet, the drawing moves, or the owner changes their mind. Pick one and watch what the contractor is told.`}
        />
        <JobLab />
      </div>
    </section>
  );
}

/* ------------------------------------------------------------------
   3. The eight fault checks, read from the committed benchmark results
   ------------------------------------------------------------------ */

const checkText = {
  'everyone-is-asked': 'Everyone who can do the work is asked',
  'cancel-reaches-every-branch': 'Canceling stops every company, two levels down',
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
          We wrote these checks ourselves, and the agents in them are scripts. They show what the standard
          guarantees, not how well a model prices a change. Shared jobs are experimental and may still change.{' '}
          <a href={`${GITHUB}/tree/main/benchmarks`} target="_blank" rel="noopener noreferrer">
            Run the benchmark
          </a>
        </p>
      </div>
    </section>
  );
}

/* ------------------------------------------------------------------
   4. Code
   ------------------------------------------------------------------ */

const askCode = `from taco import Ask, TacoAgent

agent = TacoAgent(card, peers=["https://mech.example/", "https://elec.example/"])

result = await agent.fan_out(
    [Ask(peer, "change-order-analysis", change)
     for peer in agent.find_peers("change-order-analysis")],
    deadline=60,             # seconds; late agents are canceled
    basis={"M-201": "4"},    # the drawing revision to work from
    hop="subcontracted",     # they are other companies
)

for reply in result.answers:
    print(reply.peer.name, reply.data)
for reply in result.not_usable:    # nobody goes missing silently
    print(reply.peer.name, reply.state, reply.reason)`;

const roundsCode = `# One answer often changes the next question.
# You write one function: given the answers so far, who should be asked what?

def questions(answers):
    needs = collect_needs(answers)          # empty the first time
    return [
        Ask(peer, "change-order-analysis", {"change": change, "needs": needs[trade]})
        for trade, peer in trades.items()
        if trade == "mechanical" or needs[trade]
    ]

# TACO asks again until nothing changes.
result = await agent.coordinate(questions, deadline=600, hop="subcontracted")

if result.complete:
    total = sum(reply.data["totalCostImpact"] for reply in result.answers)`;

const approveCode = `from taco import request_approval

async def quote(task, data):
    artifact = build_quote(data)
    # Waits here. No message from another agent can approve it.
    return await request_approval(artifact, commitment="firm-offer")

# In your own tool, behind your own login:
for item in agent.pending_approvals():
    show(item.artifact)
    agent.approve(item.approval_id, person="Priya Nair")`;

const exposeCode = `from taco import ConstructionAgentCard, ConstructionSkill

card = ConstructionAgentCard(
    name="My Mechanical Takeoff Agent",
    trade="mechanical",
    csi_divisions=["22", "23"],
    skills=[
        ConstructionSkill(
            id="generate-bom",
            task_type="takeoff",
            output_schema="bom-v1",
        )
    ],
)

# Serve the agent card for discovery
card.serve(host="0.0.0.0", port=8080)`;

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

function QuickStart() {
  return (
    <section className="sheet sheet--alt" id="quickstart">
      <div className="container quick">
        <div>
          <SheetHead
            title="Your agent, on the job."
            lede="Serve an agent, then let it work with others. The SDK is Python; the standard is plain JSON over HTTP, so any language can join."
          />
          <InstallTabs />
          <p className="quick__more">
            <Link to="/docs/jobs-across-companies">Read the guide to jobs across companies</Link>
          </p>
        </div>
        <div className="code-section">
          <Tabs>
            <TabItem value="expose" label="Serve an agent" default>
              <CodeBlock language="python">{exposeCode}</CodeBlock>
            </TabItem>
            <TabItem value="ask" label="Ask several">
              <CodeBlock language="python">{askCode}</CodeBlock>
            </TabItem>
            <TabItem value="rounds" label="Ask in rounds">
              <CodeBlock language="python">{roundsCode}</CodeBlock>
            </TabItem>
            <TabItem value="approve" label="Wait for a person">
              <CodeBlock language="python">{approveCode}</CodeBlock>
            </TabItem>
          </Tabs>
        </div>
      </div>
    </section>
  );
}

/* ------------------------------------------------------------------
   5. The vocabulary underneath
   ------------------------------------------------------------------ */

function Vocabulary({taskTypeCount, schemaCount}) {
  return (
    <section className="sheet" id="defines">
      <div className="container">
        <SheetHead
          title="One vocabulary for every construction agent."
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
              Typed JSON for what moves between trades. One agent’s output is valid input for the next, so
              nobody writes a mapping.
            </p>
            <Link to="/docs/schemas/">Read the schemas</Link>
          </div>
          <div className="pillar">
            <h3 className="pillar__title">Discovery by trade</h3>
            <p className="pillar__body">
              Find the mechanical estimator that knows Division 23 and works with Procore. Trade, CSI
              division and platform are part of every agent card.
            </p>
            <Link to="/docs/agent-card-extensions">See the agent card fields</Link>
          </div>
        </div>
      </div>
    </section>
  );
}

/* ------------------------------------------------------------------
   6. How TACO fits with A2A and MCP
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
   7. What TACO is and is not
   ------------------------------------------------------------------ */

const generalNotes = [
  {
    title: 'An ontology on A2A, not a new protocol.',
    body: 'TACO uses A2A’s native extension points. Every TACO agent is a valid A2A agent, and clients that don’t know TACO ignore the extensions.',
  },
  {
    title: 'What goes in and what comes out. Never how.',
    body: 'TACO types the inputs and outputs of a task. Agents stay opaque; how one produces an estimate is its own business.',
  },
  {
    title: 'Not a replacement for the platforms you run.',
    body: 'Procore, Autodesk Construction Cloud, Bluebeam and your homegrown tools stay where they are. A sidecar makes them discoverable and callable as agents.',
  },
  {
    title: 'AI is optional.',
    body: 'A sidecar in front of legacy software, a human-in-the-loop tool, an adapter for a scheduling engine: if it speaks A2A and follows the schemas, it is a TACO agent.',
  },
  {
    title: 'Construction-native fields, not tags.',
    body: 'Trade, CSI division, project phase and platform integration are first-class in the agent card, so discovery and scopes can use them.',
  },
  {
    title: 'Open, and written in public.',
    body: 'Apache 2.0. Every task type, schema and extension is proposed, discussed and versioned on GitHub.',
  },
];

function GeneralNotes() {
  return (
    <section className="sheet" id="notes">
      <div className="container">
        <SheetHead
          title="What TACO is, and what it is not."
        />
        <ol className="notes">
          {generalNotes.map((n, i) => (
            <li className="note" key={n.title}>
              <span className="note__num">{String(i + 1).padStart(2, '0')}</span>
              <div>
                <div className="note__title">{n.title}</div>
                <p className="note__body">{n.body}</p>
              </div>
            </li>
          ))}
        </ol>
      </div>
    </section>
  );
}

/* ------------------------------------------------------------------
   8. Status, entry points and call to action
   ------------------------------------------------------------------ */

const paths = [
  {
    who: 'Developers',
    title: 'Build your first agent',
    body: 'Define your trade, declare schemas, serve an agent card. Five minutes to a discoverable agent.',
    to: '/docs/getting-started/build-agent',
  },
  {
    who: 'Platform vendors',
    title: 'Integrate your platform',
    body: 'Add an agent sidecar in front of what you already run and map its capabilities to TACO task types.',
    to: '/docs/getting-started/integrate-platform',
  },
  {
    who: 'GCs, subs, owners',
    title: 'Why TACO, in plain language',
    body: 'The superintendent’s vocabulary, machine-readable. What changes on a project when agents share it.',
    to: '/docs/why-taco',
  },
  {
    who: 'Contributors',
    title: 'Help write the standard',
    body: 'Propose a task type, review a schema, or bring a trade we haven’t covered yet.',
    href: `${GITHUB}/blob/main/CONTRIBUTING.md`,
  },
];

function Status({protocolVersion}) {
  return (
    <section className="sheet" id="status">
      <div className="container">
        <SheetHead
          title="Early, open, and written in public."
          lede="TACO is in active development. Here is what exists today, what is in flight, and where to come in."
        />
        <div className="status">
          <div className="status__col">
            <h3 className="status__h">Shipped in {protocolVersion}</h3>
            <ul>
              <li>Construction agent card extensions: trade, CSI divisions, project types, integrations</li>
              <li>Six typed schemas and the task-type vocabulary</li>
              <li>Jobs shared by several agents: rounds, limits, cancel and approvals (experimental)</li>
              <li>Python SDK that speaks A2A v1 and v0.3</li>
              <li>Scopes, trust tiers, mTLS, PKCE and device-code declarations</li>
              <li>Agent registry, task persistence, and a live agent monitor</li>
            </ul>
          </div>
          <div className="status__col">
            <h3 className="status__h">In flight</h3>
            <ul>
              <li>A full comparison of shared jobs with real language models</li>
              <li>New schemas and task types, proposed and reviewed as GitHub issues</li>
              <li>More reference agents and sidecar examples</li>
            </ul>
          </div>
          <div className="status__col">
            <h3 className="status__h">Who is shipping</h3>
            <ul>
              <li>
                <a href="https://pelles.ai" target="_blank" rel="noopener noreferrer">
                  Pelles
                </a>{' '}
                initiated TACO and maintains the SDK and reference agents
              </li>
              <li>
                Built on the{' '}
                <a href="https://a2a-protocol.org" target="_blank" rel="noopener noreferrer">
                  A2A protocol
                </a>{' '}
                under the Linux Foundation
              </li>
              <li>
                Building with it?{' '}
                <a href={`${GITHUB}/blob/main/README.md`} target="_blank" rel="noopener noreferrer">
                  Open a PR to be listed
                </a>
              </li>
            </ul>
          </div>
        </div>

        <div className="paths">
          {paths.map((p) => {
            const inner = (
              <>
                <span className="path__who">{p.who}</span>
                <span className="path__title">{p.title}</span>
                <span className="path__body">{p.body}</span>
              </>
            );
            return p.href ? (
              <a className="path" href={p.href} target="_blank" rel="noopener noreferrer" key={p.who}>
                {inner}
              </a>
            ) : (
              <Link className="path" to={p.to} key={p.who}>
                {inner}
              </Link>
            );
          })}
        </div>

        <div className="cta">
          <div>
            <Heading as="h2" className="cta__title">
              Help write the standard.
            </Heading>
            <p className="cta__body">
              We are looking for construction technology companies, trade contractors,
              GCs and platform vendors to shape the schemas and build the ecosystem.
            </p>
          </div>
          <div className="cta__actions">
            <a className="btn btn--primary" href={GITHUB} target="_blank" rel="noopener noreferrer">
              Star on GitHub
            </a>
            <a
              className="btn btn--ghost"
              href={`${GITHUB}/discussions`}
              target="_blank"
              rel="noopener noreferrer">
              Join the discussion
            </a>
          </div>
        </div>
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
      title="The open standard for construction agents that work together"
      description="TACO is the open standard that lets AI agents from different construction companies work one job together: shared task types and schemas, rounds, limits, cancel and human approval, on top of the A2A protocol.">
      <Hero />
      <main>
        <BreakIt />
        <Checks />
        <QuickStart />
        <Vocabulary {...facts} />
        <Stack />
        <GeneralNotes />
        <Status {...facts} />
      </main>
    </Layout>
  );
}
