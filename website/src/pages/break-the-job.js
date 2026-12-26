import {useEffect, useMemo, useRef, useState} from 'react';
import Head from '@docusaurus/Head';
import Link from '@docusaurus/Link';
import Layout from '@theme/Layout';
import Heading from '@theme/Heading';

import {Total} from '@site/src/components/dusk/Stage';
import JobStage from '@site/src/components/job/JobStage';
import {Sheet} from '@site/src/components/job/Rounds';
import useJob from '@site/src/components/job/useJob';
import {BEHAVIORS, canDo, describe, fromQuery, toQuery, verdict} from '@site/src/lib/break-job';
import {TRADES, roundsOf, stateAt} from '@site/src/lib/job';
import {NAMES, money} from '@site/src/lib/trades';

const FILE = 'https://github.com/pelles-ai/taco/blob/main/website/static/data/break-the-job.py';

const SAYS = {
  idle: '',
  asked: 'Working',
  quiet: 'No answer yet',
  late: 'No answer',
  stopped: 'Stopped',
  failed: 'Not usable',
  'out-of-date': 'Out of date',
};

/** What each company does now: the last thing it was told. */
function told(acts, trade) {
  const last = acts.filter((a) => a.to === trade).at(-1);
  return last ? last.do : 'normal';
}

function Company({trade, agent, value, disabled, onChange}) {
  const priced = ['answered', 'old'].includes(agent.state);
  return (
    <li className={`crew crew--${agent.state}`}>
      <label htmlFor={`do-${trade}`}>{NAMES[trade]}</label>
      <span className="crew__state">{priced ? money(agent.cost) : SAYS[agent.state]}</span>
      <select
        id={`do-${trade}`}
        className={value === 'normal' ? '' : 'is-broken'}
        value={value}
        disabled={disabled}
        onChange={(e) => onChange(e.target.value)}>
        <option value="normal">Does its part</option>
        {Object.entries(BEHAVIORS)
          .filter(([how]) => canDo(trade, how))
          .map(([how, text]) => (
            <option key={how} value={how}>
              {text}
            </option>
          ))}
      </select>
    </li>
  );
}

function Switch({checked, disabled, onChange, title, children}) {
  return (
    <label className="switch">
      <input type="checkbox" role="switch" checked={checked} disabled={disabled} onChange={(e) => onChange(e.target.checked)} />
      <span>
        <b>{title}</b>
        {children}
      </span>
    </label>
  );
}

function CopyLink({query}) {
  const [state, setState] = useState('');
  const url = () => `${window.location.origin}${window.location.pathname}${query ? `?${query}` : ''}`;
  const copy = async () => {
    window.history.replaceState(null, '', url());
    try {
      await navigator.clipboard.writeText(url());
      setState('Link copied');
    } catch {
      setState('It’s in the address bar');
    }
    setTimeout(() => setState(''), 2500);
  };
  return (
    <button type="button" className="btn btn--soft" onClick={copy}>
      <span aria-live="polite">{state || 'Copy link'}</span>
    </button>
  );
}

export default function BreakTheJob() {
  const [shared, setShared] = useState(true);
  const [deadline, setDeadline] = useState(true);
  const [linked, setLinked] = useState(false);
  const job = useJob([]);
  const {phase, events, acts, setActs} = job;
  const buttons = useRef(null);

  // A link says how somebody broke a job. The page is built without one.
  useEffect(() => {
    const from = fromQuery(window.location.search);
    if (!from.acts.length && from.shared && from.deadline) return;
    setShared(from.shared);
    setDeadline(from.deadline);
    setActs(from.acts);
    setLinked(from.acts.length > 0);
  }, [setActs]);

  // The button that was pressed goes away; the keyboard moves on to the one that replaces it.
  useEffect(() => {
    if (phase === 'idle' || document.activeElement !== document.body) return;
    buttons.current.querySelector('button:enabled')?.focus({preventScroll: true});
  }, [phase]);

  const state = useMemo(() => stateAt(events, Infinity), [events]);
  const rounds = useMemo(() => roundsOf(events), [events]);
  const said = useMemo(() => verdict(events), [events]);
  const idle = phase === 'idle';
  const running = phase === 'running';
  const over = phase === 'over';
  const canceled = events.some((e) => e.type === 'cancel');
  const revised = events.some((e) => e.type === 'revision');
  // The answer cannot change any more once this shows.
  const done = over || Boolean(state.settled);
  const total = state.settled ? state.settled.cost : state.cost;

  const begin = (options = {}) => {
    const next = {shared, deadline, ...options};
    setShared(next.shared);
    job.stop(() => job.start({...next, script: acts}));
  };
  const again = () => {
    setLinked(false);
    window.history.replaceState(null, '', window.location.pathname);
    job.stop(job.clear);
  };
  const change = (trade, how) => {
    if (running) {
      job.act({do: how, to: trade});
      return;
    }
    // Before the start there is nothing to undo: only the last choice counts.
    setActs([...acts.filter((a) => a.to !== trade), ...(how === 'normal' ? [] : [{do: how, to: trade, t: 0}])]);
  };

  let words = {
    title: 'Break the job',
    text: 'A bigger rooftop unit touches six trades. Their agents have to find the whole price together. Start the job, then try to make them get it wrong.',
  };
  if (job.error) words = {title: 'That didn’t work.', text: job.error};
  else if (said) words = said;
  else if (phase === 'starting') {
    words = {title: 'Getting the agents ready', text: `${job.note || 'Starting the job'}. The first time this downloads about 25 MB; after that it starts at once.`};
  } else if (running) {
    words = {title: 'Now break it.', text: 'Tell a company to misbehave: it starts with its next answer. Or change the drawing, or cancel the job.'};
  } else if (linked && idle) {
    words = {title: 'Somebody broke this job.', text: `${describe(acts).join('. ')}. Run it and see what happens.`};
  }

  return (
    <Layout
      wrapperClassName="home breaks"
      title="Break the job"
      description="Run nine real TACO agents in your browser and try to break the job they share: silence a company, change the drawing halfway, cancel it, or take away the shared job and watch what gets through.">
      <Head>
        <html data-page="home" />
      </Head>
      <main>
        <section className="breaker">
          <JobStage agents={state.agents} started={!idle && phase !== 'starting'} dark={canceled} />
          <div className="breaker__panel">
            <div className={`breaker__words breaker__words--${said?.tone ?? 'plain'}`} aria-live="polite">
              <Heading as="h1">{words.title}</Heading>
              <p>{words.text}</p>
            </div>
            <ul className="crews" aria-label="The six trades">
              {TRADES.map((trade) => (
                <Company
                  key={trade}
                  trade={trade}
                  agent={state.agents[trade]}
                  value={told(acts, trade)}
                  disabled={!(idle || (running && !done && !canceled))}
                  onChange={(how) => change(trade, how)}
                />
              ))}
            </ul>
            {idle || phase === 'starting' ? (
              <div className="switches">
                <Switch title="Shared job" checked={shared} disabled={!idle} onChange={setShared}>
                  {shared ? 'TACO keeps track of who, when and which drawing.' : 'A plain loop asks the same questions.'}
                </Switch>
                {shared ? (
                  <Switch title="Deadline" checked={deadline} disabled={!idle} onChange={setDeadline}>
                    {deadline ? 'Six seconds to answer each round.' : 'They can take as long as they like.'}
                  </Switch>
                ) : null}
              </div>
            ) : null}
            <div className="breaker__do" ref={buttons}>
              {idle ? (
                <button type="button" className="btn btn--primary" onClick={() => begin()}>
                  {linked ? 'Run this job' : 'Start the job'}
                </button>
              ) : null}
              {phase === 'starting' ? (
                <button type="button" className="btn btn--primary" disabled>
                  Starting
                </button>
              ) : null}
              {running && !done && !canceled ? (
                <>
                  <button type="button" className="btn btn--primary" disabled={revised} onClick={() => job.act({do: 'revise'})}>
                    {revised ? 'Drawing changed' : 'Change the drawing'}
                  </button>
                  <button type="button" className="btn btn--soft" onClick={() => job.act({do: 'cancel'})}>
                    Cancel the job
                  </button>
                  {said?.tone === 'stuck' ? (
                    <button type="button" className="btn btn--soft" onClick={again}>
                      Start over
                    </button>
                  ) : null}
                </>
              ) : null}
              {over ? (
                <>
                  {acts.length ? (
                    <>
                      <button type="button" className="btn btn--primary" onClick={() => begin({shared: !shared})}>
                        {shared ? 'Same again, no shared job' : 'Same again, shared job'}
                      </button>
                      <CopyLink query={toQuery({acts, shared, deadline})} />
                    </>
                  ) : null}
                  <button type="button" className={`btn ${acts.length ? 'btn--soft' : 'btn--primary'}`} onClick={again}>
                    Start over
                  </button>
                </>
              ) : null}
            </div>
          </div>
          {!idle && phase !== 'starting' ? (
            <div className="breaker__total">
              <span>
                {canceled
                  ? 'Canceled'
                  : state.settled
                    ? state.settled.complete
                      ? 'It says: complete'
                      : 'It says: not complete'
                    : `Round ${Math.max(1, rounds.length)}, so far`}
              </span>
              <Total value={total} />
            </div>
          ) : null}
        </section>

        {rounds.length ? (
          <section className="breaks__part">
            <Heading as="h2">Who was asked, and what they said</Heading>
            <div className="rounds">
              <Sheet rounds={rounds} />
            </div>
          </section>
        ) : null}

        <section className="breaks__part breaks__fine">
          <div>
            <Heading as="h2">What is real here</Heading>
            <p>
              Nine agents built with taco-agent {job.sdk}, the package you install, run in this tab and talk A2A to each
              other through memory instead of a network. They are short scripts with made-up prices. No AI model is involved.
            </p>
            <p>
              Run the same job on your own machine, or change it: <a href={FILE}>break-the-job.py</a>
            </p>
          </div>
          <div>
            <Heading as="h2">What TACO does, and what it doesn’t</Heading>
            <p>
              Deadlines, prices for an old drawing, circles and canceling at every company are handled by the shared job. It
              is experimental and may still change.
            </p>
            <p>
              Noticing that a company left something out, or didn’t say what it needs, takes a check of a few lines that
              this job adds itself. We have <a href="https://github.com/pelles-ai/taco/pull/94">proposed it as a rule</a>.
              An agent that says it covered something and didn’t still gets past it.
            </p>
            <p>
              Without the shared job, the same agents answer the same questions in a plain loop. A careful developer could
              add these protections to it by hand. <Link to="/docs/jobs-across-companies">See how a shared job does it</Link>
            </p>
          </div>
        </section>
      </main>
    </Layout>
  );
}
