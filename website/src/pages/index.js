import {useRef, useState} from 'react';
import {flushSync} from 'react-dom';
import Head from '@docusaurus/Head';
import Link from '@docusaurus/Link';
import Layout from '@theme/Layout';
import Heading from '@theme/Heading';

import AgentPrompt from '@site/src/components/AgentPrompt';
import Lesson from '@site/src/components/dusk/Lesson';
import Stage, {StepPrices} from '@site/src/components/dusk/Stage';
import {PRICES, STEPS} from '@site/src/data/home-story';
import questions from '@site/src/data/questions';
import {money} from '@site/src/lib/trades';

const FEEDER = money(PRICES.electrical[2]);

function Hero() {
  return (
    <header className="opening">
      <Heading as="h1">Let your agent work with theirs.</Heading>
      <p className="opening__lede">
        TACO is the open standard that lets AI agents from different construction companies work on the same job.
      </p>
      <div className="opening__do">
        <a className="btn btn--primary" href="#start">
          Put my agent on a job
        </a>
        <a className="btn btn--soft" href="#job">
          See how a job runs
        </a>
      </div>
      <p className="opening__new">
        New to this? <a href="#learn">Learn what agents, MCP, A2A and swarms are</a>
      </p>
    </header>
  );
}

/** One change, told a step at a time while the building behind it lights up. */
function Job() {
  return (
    <section className="story" id="job" aria-label="How a job runs">
      {STEPS.map(({title, text}, i) => (
        <article key={title} data-stop>
          <div className="story__words">
            <Heading as="h2">{title}</Heading>
            <p>{text}</p>
            <StepPrices step={i + 1} />
          </div>
        </article>
      ))}
    </section>
  );
}

function Point() {
  return (
    <section className="told" data-stop>
      <Heading as="h2">
        It looked like {money(STEPS[0].total)}.
        <br />
        It was {money(STEPS.at(-1).total)}.
      </Heading>
      <p>
        Usually the first price gets agreed, and the rest turns up later, one phone call at a time. When every answer says
        what else it touches, and the agents keep asking, the whole price can turn up before anyone agrees to it.
      </p>
      <p className="told__note">
        This is a recording of nine agents working together: a general contractor, six trades and two suppliers. They are
        simple scripts with made-up prices, so it shows how the asking works, not how well an AI prices a change.{' '}
        <Link to="/how-it-works">See every price and message</Link>, or <Link to="/break-the-job">try to break the job yourself</Link>
      </p>
    </section>
  );
}

const SAY = {
  waiting: 'Waiting for you.',
  approved: `Approved. ${FEEDER} is firm.`,
  refused: 'Not approved. Nothing is firm.',
};

function Control({answer, onAnswer}) {
  const buttons = useRef(null);
  // The button that was pressed goes away; the keyboard moves on to the one that replaces it.
  const say = (next) => {
    flushSync(() => onAnswer(next));
    buttons.current.querySelector('button').focus({preventScroll: true});
  };

  return (
    <section className="told" id="control" data-stop>
      <Heading as="h2">Your agent does the work. You still decide.</Heading>
      <p>
        Say you are the electrician. The general contractor has your agent’s estimate and now asks for a firm price. Your agent
        gets the offer ready and stops there. The contractor sees your answer, not your suppliers or your budget.
      </p>
      <div className="offer">
        <p className="offer__from">Your agent’s offer</p>
        <h3>Transformer and feeder for the larger unit</h3>
        <p className="offer__price">{FEEDER}</p>
        <p className="offer__say" aria-live="polite">
          {SAY[answer]}
        </p>
        <div className="offer__do" ref={buttons}>
          {answer === 'waiting' ? (
            <>
              <button type="button" className="btn btn--primary" onClick={() => say('approved')}>
                Approve
              </button>
              <button type="button" className="btn btn--soft" onClick={() => say('refused')}>
                Don’t approve
              </button>
            </>
          ) : (
            <button type="button" className="btn btn--soft" onClick={() => say('waiting')}>
              Decide again
            </button>
          )}
        </div>
      </div>
      <p className="told__note">
        While you decide, the task waits. In A2A that state is called <code>auth-required</code>. If your agent is built with
        the TACO SDK, no message from another agent can release it.
      </p>
    </section>
  );
}

function Start() {
  return (
    <section className="begin" id="start" data-stage-end>
      <Heading as="h2">Where do you want to start?</Heading>
      <div className="begin__ways">
        <div>
          <h3>I build software</h3>
          <p>Give this to your coding agent. It puts a TACO agent in front of the code you already have, so other companies’
            agents can ask it for work.</p>
          <AgentPrompt />
          <p>
            Or <Link to="/playground">run an agent in your browser</Link>, with nothing to install, or{' '}
            <Link to="/docs/getting-started/build-agent">build one by hand</Link>.
          </p>
        </div>
        <div>
          <h3>I work at a contractor</h3>
          <p>You don’t need an agent yet. The guide says what TACO changes on a job, what you need to take part, and what to ask
            the companies that make your software.</p>
          <Link className="btn btn--soft" to="/docs/for-contractors">
            Read the contractor’s guide
          </Link>
        </div>
      </div>
      <div className="begin__ask">
        <Heading as="h2">Good to know first</Heading>
        <div>
          {questions
            .filter((x) => x.home)
            .map((x) => (
              <details key={x.q}>
                <summary>{x.q}</summary>
                <p>{x.a}</p>
              </details>
            ))}
          <p>
            <Link to="/how-it-works#questions">More questions and answers</Link>
          </p>
        </div>
      </div>
      <p className="begin__fine">
        Free and open source under Apache 2.0. Built on the A2A protocol. Working jobs across companies is experimental and
        may still change.
      </p>
    </section>
  );
}

export default function Home() {
  const [answer, setAnswer] = useState('waiting');

  return (
    <Layout
      wrapperClassName="home"
      title="Let your agent work with theirs"
      description="TACO is the open standard that lets AI agents from different construction companies work on the same job: they ask each other, find the whole price, and wait for a person to approve it.">
      {/* It is dusk here in either color theme, and the bar stands on the picture. */}
      <Head>
        <html data-page="home" />
      </Head>
      <Stage approved={answer === 'approved'} />
      <Hero />
      <main>
        <Job />
        <Point />
        <Lesson />
        <Control answer={answer} onAnswer={setAnswer} />
        <Start />
      </main>
    </Layout>
  );
}
