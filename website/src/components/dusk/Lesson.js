import {useRef, useState} from 'react';
import {flushSync} from 'react-dom';
import Link from '@docusaurus/Link';
import useBaseUrl from '@docusaurus/useBaseUrl';
import Heading from '@theme/Heading';

import {ASKED, BY, CHOICES, MESSAGE, QUIZ, REPLIED, ROUTE} from '@site/src/data/lesson';

function Agent() {
  return (
    <section className="told" id="learn" data-stop>
      <Heading as="h2">How did they do that? Start with one agent.</Heading>
      <p>
        An agent is software you can hand a job to. You give it a goal, not a list of clicks. It works out the steps, does
        them, and comes back with an answer or a question.
      </p>
      <p>
        Let’s follow one of the nine. It belongs to the electrician, and its job is to answer this: the new unit needs 84
        amps, so what will that cost?
      </p>
      <p className="told__note">
        Many agents use an AI model to work out the steps. They don’t have to. A set of rules or a spreadsheet can stand
        behind one too.
      </p>
    </section>
  );
}

function Tools() {
  return (
    <section className="told" data-stop>
      <Heading as="h2">
        It needs tools. <span className="by by--mcp">MCP</span> connects them.
      </Heading>
      <p>
        To price the work, it has to look things up: the price list, the panel schedule, the drawings. MCP, the Model
        Context Protocol, is one standard plug for all of them. Without it, somebody builds a new connection for every tool.
      </p>
      <p className="told__note">
        In practice, a small program called an MCP server stands in front of one or more tools. The agent asks it for a list
        of what it can do (<code>tools/list</code>), then uses what it needs (<code>tools/call</code>). Our recorded
        agents are simple enough to do without MCP. TACO works either way.
      </p>
    </section>
  );
}

function Others() {
  return (
    <section className="told" data-stop>
      <Heading as="h2">
        It meets other agents. <span className="by by--a2a">A2A</span> connects those.
      </Heading>
      <p>
        The general contractor can’t look inside the electrician’s price list, so its agent asks the electrician’s agent
        instead. A2A, the Agent2Agent protocol, is how one agent asks another.
      </p>
      <ol className="asks">
        <li>
          <b>Find it.</b> An agent starts from the other company’s web address. A card there says who their agent is, what
          it can do and how to sign in.
          <code>/.well-known/agent-card.json</code>
        </li>
        <li>
          <b>Ask it.</b> The question goes over the web as JSON, plain text that software can read.
          <code>SendMessage</code>
        </li>
        <li>
          <b>Follow it.</b> The work becomes a task you can check on. It can finish, fail, be refused or wait for a person.
          <code>TASK_STATE_WORKING</code>
        </li>
      </ol>
    </section>
  );
}

/** A value the way it stands in the message, with room to breathe. */
function inJson(value) {
  if (typeof value !== 'object') return JSON.stringify(value);
  return `{${Object.entries(value)
    .map(([k, v]) => `"${k}": ${JSON.stringify(v)}`)
    .join(', ')}}`;
}

/** The field's name: the last part of its address that is not a position in a list. */
const fieldOf = (at) => at.split('.').filter((part) => !/^\d+$/.test(part)).at(-1);

function Lines({title, lines}) {
  return (
    <div>
      <h3>{title}</h3>
      <dl className="lines">
        {lines.map(({by, at, value, means, next}) => (
          <div key={at} className={`lines__one by--${by}`}>
            <dt>
              <code>
                {fieldOf(at)}: {inJson(value)}
              </code>
              <span className="sr-only"> ({BY[by].name})</span>
            </dt>
            <dd>
              {means}
              {next ? <strong> This line is why the job goes on.</strong> : null}
            </dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

/** The message with nothing left out, fetched when somebody asks for it. */
function Whole() {
  const file = useBaseUrl(`/data/job-wire/${MESSAGE.run}.json`);
  const [text, setText] = useState('');

  const load = async (e) => {
    if (!e.currentTarget.open || text.startsWith('{')) return;
    try {
      const {messages} = await (await fetch(file)).json();
      setText(JSON.stringify(messages[MESSAGE.id], null, 2));
    } catch {
      setText('The message could not be loaded. Close this and open it to try again.');
    }
  };

  return (
    <details className="whole" onToggle={load}>
      <summary>Read the whole message as it was sent</summary>
      <pre tabIndex={0} aria-label="The question and the reply as JSON">
        {text}
      </pre>
    </details>
  );
}

function Message() {
  return (
    <section className="told told--wide" id="message" data-stop>
      <Heading as="h2">
        They need the same words. That is <span className="by by--taco">TACO</span>.
      </Heading>
      <p>
        A2A delivers a message without knowing what a change order is. (It is the priced change to a job, like this one.)
        TACO adds the construction part. Below is the recorded question and its reply, with each line in plain words. The
        color shows whose rule the line follows.
      </p>
      <ul className="key">
        {Object.entries(BY).map(([by, {name, says}]) => (
          <li key={by} className={`by--${by}`}>
            <b>{name}</b> {says}
          </li>
        ))}
      </ul>
      <div className="message">
        <Lines title="The general contractor’s agent asks" lines={ASKED} />
        <Lines title="The electrician’s agent answers" lines={REPLIED} />
      </div>
      <p className="told__note">
        TACO doesn’t say yet how one trade names what it <code>needs</code> from another. The agents in this job agreed on
        that themselves. The TACO SDK, a free Python library, runs the rounds that follow from it.
      </p>
      <Whole />
    </section>
  );
}

function Swarm() {
  return (
    <section className="told" id="swarm" data-stop>
      <Heading as="h2">One answer raises the next question. That is a swarm.</Heading>
      <p>
        The electrician’s answer said a room gets hot, so the general contractor’s agent asked mechanical again. Every answer
        can name what it needs from others, and they are asked next. Nobody planned that route. It took {ROUTE.length}{' '}
        questions until no answer changed anything, and two of them went to suppliers: mechanical and electrical each asked
        their own for a price.
      </p>
      <p>
        Left alone, agents can ask in circles, work from old drawings or wait forever. So a job on
        TACO has a deadline, a depth limit and a drawing revision, and every question carries them. The SDK passes a cancel on
        to everyone and tells you if it couldn’t stop them all.
      </p>
      <p className="told__note">
        People use “swarm” in different ways. We mean many agents, owned by different companies, on one job. Our docs call it
        a shared job. This part of TACO is experimental. <Link to="/how-it-works#checks">See how we tried to break it</Link>
      </p>
    </section>
  );
}

function Quiz() {
  const [at, setAt] = useState(0);
  const [picked, setPicked] = useState(null);
  const [right, setRight] = useState(0);
  const card = useRef(null);
  const done = at === QUIZ.length;
  const {q, a, why} = QUIZ[Math.min(at, QUIZ.length - 1)];

  const pick = (choice) => {
    if (picked) return;
    setPicked(choice);
    if (choice === a) setRight(right + 1);
  };
  // The button that was pressed goes away, so the keyboard moves on to the next choice.
  const go = (next) => {
    flushSync(() => {
      setPicked(null);
      setAt(next);
      if (!next) setRight(0);
    });
    card.current.querySelector('button').focus({preventScroll: true});
  };

  return (
    <div className="quiz" ref={card}>
      <p className="quiz__count">{done ? 'That was all of them' : `Try it: which one is this? ${at + 1} of ${QUIZ.length}`}</p>
      <p className="quiz__q" aria-live="polite">
        {done ? `You got ${right} of ${QUIZ.length}.` : q}
      </p>
      {done ? null : (
        <div className="quiz__choices">
          {CHOICES.map((choice) => (
            <button
              key={choice}
              type="button"
              aria-disabled={picked ? true : undefined}
              data-is={picked ? (choice === a ? 'right' : choice === picked ? 'wrong' : 'other') : undefined}
              onClick={() => pick(choice)}>
              {choice}
            </button>
          ))}
        </div>
      )}
      <p className="quiz__why" aria-live="polite">
        {picked ? (
          <>
            <b>{picked === a ? 'Yes.' : `It’s ${a === 'Swarm' ? 'the swarm' : a}.`}</b> {why}
          </>
        ) : null}
      </p>
      {picked || done ? (
        <button type="button" className="btn btn--soft" onClick={() => go(done ? 0 : at + 1)}>
          {done ? 'Start again' : at + 1 === QUIZ.length ? 'See how you did' : 'Next one'}
        </button>
      ) : null}
    </div>
  );
}

function Recap() {
  return (
    <section className="told told--wide" id="recap" data-stop>
      <div className="recap">
        <div>
          <Heading as="h2">Now you know how it works.</Heading>
          <p>
            An agent reaches its tools through <b className="by by--mcp">MCP</b> and other agents through{' '}
            <b className="by by--a2a">A2A</b>. <b className="by by--taco">TACO</b> gives them the same words. When many
            of them work on one job, and each answer can raise the next question, that is a <b>swarm</b>.
          </p>
          <p className="recap__more">
            To go further, read <Link to="/docs/protocol-stack">A2A, MCP and TACO side by side</Link>, look up any word in{' '}
            <Link to="/docs/glossary">the glossary</Link>, or <Link to="/how-it-works">open every message of this job</Link>.
          </p>
        </div>
        <Quiz />
      </div>
    </section>
  );
}

/** The same job again, slowly: one agent, its tools, a second agent, their words, and all nine together. */
export default function Lesson() {
  return (
    <>
      <Agent />
      <Tools />
      <Others />
      <Message />
      <Swarm />
      <Recap />
    </>
  );
}
