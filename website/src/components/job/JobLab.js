import {useEffect, useMemo, useRef, useState} from 'react';
import useBaseUrl from '@docusaurus/useBaseUrl';

import {NAMES, RUNS, SDK, SUPPLIERS, TRADES, duration, eventTime, money, needText, stateAt} from '@site/src/lib/job';
import Transport from './Transport';
import useJobClock, {reducedMotion} from './useJobClock';

const total = (run, type) => money(RUNS[run].find((e) => e.type === type).cost);

const STORIES = [
  {
    id: 'settle',
    title: 'Let it finish',
    watch: 'The agents ask in rounds until nothing changes. Then every company is asked for a firm price, and one signature is yours.',
  },
  {
    id: 'quiet',
    title: 'One agent goes quiet',
    watch: 'Plumbing’s agent takes the request and never replies.',
    end: `Plumbing is named as late, and the job ends instead of hanging. ${total('quiet', 'settled')} is marked incomplete, so nobody mistakes it for the total.`,
  },
  {
    id: 'revised',
    title: 'The drawing changes again',
    watch: 'Revision 5 comes out while three companies are still pricing revision 4.',
    end: `The answers based on revision 4 were caught and asked again. The total for revision 5 is ${total('revised', 'settled')}.`,
  },
  {
    id: 'canceled',
    title: 'Cancel it halfway',
    watch: 'The project manager cancels while two companies and a supplier are working.',
    end: 'Everyone stopped, including a supplier the contractor never deals with. The contractor learns that everything below stopped, not who the supplier is.',
  },
];

const SIGNED = `All six companies signed. ${total('approve', 'bound')} is a firm total, and each price carries the name of the person who approved it.`;
const REFUSED = 'You didn’t sign, so there is no firm total. Electrical is listed as failed. Your reason stays with you.';

const STATUS = {
  idle: 'Not involved yet',
  asked: 'Working',
  answered: 'Answered',
  waiting: 'Waiting for a signature',
  approved: 'Signed',
  rejected: 'Not signed',
  failed: 'Not signed',
  late: 'No answer in time',
  stopped: 'Stopped',
  old: 'Priced the old drawing',
};

const PLAIN = {idle: 'idle', asked: 'busy', waiting: 'busy', answered: 'good', approved: 'good'};
const tone = (state) => PLAIN[state] || 'bad';

function Node({id, agent, selected, onSelect}) {
  const supplier = id in SUPPLIERS;
  return (
    <button
      type="button"
      className={`node node--${id} node--${tone(agent.state)} ${supplier ? 'node--supplier' : ''} ${selected ? 'node--selected' : ''}`}
      style={{gridArea: supplier ? `${TRADES.indexOf(SUPPLIERS[id]) + 1} / 5` : `${TRADES.indexOf(id) + 1} / 3`}}
      disabled={agent.state === 'idle'}
      onClick={() => onSelect(id)}
      title="Show the last message">
      <span className="node__name">{NAMES[id]}</span>
      <span className="node__state">
        {agent.state === 'approved' ? `Signed by ${agent.person}` : supplier && agent.state === 'idle' ? 'Not asked yet' : STATUS[agent.state]}
      </span>
      {agent.cost && !supplier ? <span className="node__cost">{money(agent.cost)}</span> : null}
    </button>
  );
}

/** Lines of the diagram. Rows are equal, so they can be drawn in percent. */
function Wires({agents}) {
  const row = (i) => ((i + 0.5) / TRADES.length) * 100;
  const wires = TRADES.map((id, i) => ({id, d: `M 0 50 H 7 V ${row(i)} H 14`}));
  return (
    <>
      <svg className="lab__wires lab__wires--trades" viewBox="0 0 14 100" preserveAspectRatio="none" aria-hidden="true">
        {wires.map((w) => (
          <path key={w.id} d={w.d} className={`wire wire--${tone(agents[w.id].state)}`} />
        ))}
      </svg>
      <svg className="lab__wires lab__wires--suppliers" viewBox="0 0 14 100" preserveAspectRatio="none" aria-hidden="true">
        {Object.entries(SUPPLIERS).map(([id, buyer]) => (
          <path key={id} d={`M 0 ${row(TRADES.indexOf(buyer))} H 14`} className={`wire wire--${tone(agents[id].state)}`} />
        ))}
      </svg>
    </>
  );
}

function describe(e) {
  const who = NAMES[e.to];
  switch (e.type) {
    case 'ask':
      if (e.firm) return [`${who} is asked for a firm price`, ''];
      return [`${NAMES[e.by]} asks ${who.toLowerCase()}`, e.needs.map(needText).join(', ').replace(/^a /, 'A ')];
    case 'answer':
      if (e.old) return [`${who} answers for the old drawing`, money(e.cost)];
      return [e.firm ? `${who} sends a firm price` : `${who} answers`, money(e.cost)];
    case 'approved':
      return [`${e.person} signs for ${who.toLowerCase()}`, ''];
    case 'rejected':
      return [`${e.person} doesn’t sign`, ''];
    case 'stopped':
      return [`${who} stops`, ''];
    case 'revision':
      return ['M-201 is now at revision 5', ''];
    case 'cancel':
      return ['The project manager cancels the job', ''];
    case 'settled':
      return e.complete ? ['Nothing is left to ask', money(e.cost)] : ['Ended without everyone', money(e.cost)];
    case 'bound':
      return e.complete ? ['Every price is firm', money(e.cost)] : ['No firm total', ''];
    default:
      return [e.type, ''];
  }
}

export default function JobLab() {
  const box = useRef(null);
  const list = useRef(null);
  const started = useRef(false);
  const [story, setStory] = useState('settle');
  const [decision, setDecision] = useState(null);
  const [picked, setPicked] = useState(null);
  const [wire, setWire] = useState(null);
  const wireUrl = useBaseUrl('/data/job-wire.json');

  const runId = story === 'settle' ? (decision === 'reject' ? 'reject' : 'approve') : story;
  const run = RUNS[runId];
  const turn = story === 'settle' ? eventTime(run, 'your-turn') : null;
  const length = duration(run);
  // The recording waits for the visitor's decision.
  const end = turn !== null && !decision ? turn : length;
  const clock = useJobClock({end, box});
  const {t, play, seek} = clock;
  const state = useMemo(() => stateAt(run, t), [run, t]);
  const info = STORIES.find((s) => s.id === story);
  const deciding = story === 'settle' && !decision && t >= turn;

  useEffect(() => {
    // Start the first time it is on screen.
    const watcher = new IntersectionObserver(
      ([entry]) => {
        if (entry.isIntersecting && !started.current) {
          started.current = true;
          if (!reducedMotion()) play();
        }
      },
      {threshold: 0.35},
    );
    watcher.observe(box.current);
    return () => watcher.disconnect();
  }, [play]);

  useEffect(() => {
    // Scroll the list, never the page.
    if (list.current && !picked) list.current.scrollTop = list.current.scrollHeight;
  }, [state.log.length, picked]);

  const choose = (id) => {
    started.current = true;
    setStory(id);
    setDecision(null);
    setPicked(null);
    seek(0);
    if (reducedMotion()) seek(id === 'settle' ? eventTime(RUNS.approve, 'your-turn') : duration(RUNS[id]));
    else play();
  };
  const decide = (what) => {
    setDecision(what);
    if (reducedMotion()) seek(duration(RUNS[what]));
    else play();
  };
  const open = async (id, direction) => {
    clock.pause();
    setPicked({id, direction});
    if (!wire) {
      try {
        const response = await fetch(wireUrl);
        if (!response.ok) throw new Error(String(response.status));
        setWire(await response.json());
      } catch {
        setWire({failed: true});
      }
    }
  };
  const openLast = (agent) => {
    const last = [...state.log].reverse().find((e) => e.to === agent && (e.type === 'ask' || e.type === 'answer'));
    if (last) open(last.id, last.type === 'ask' ? 'request' : 'response');
  };

  const message = picked && wire && !wire.failed ? wire.runs[runId]?.[picked.id]?.[picked.direction] : null;
  const asked = picked ? run.find((e) => e.type === 'ask' && e.id === picked.id) : null;
  const finished = t >= length;
  const verdict = !finished ? null : story === 'settle' ? (decision === 'reject' ? REFUSED : SIGNED) : info.end;

  return (
    <div className="lab" ref={box}>
      <div className="lab__stories" role="group" aria-label="What happens to the job">
        {STORIES.map((s) => (
          <button
            key={s.id}
            type="button"
            aria-pressed={s.id === story}
            className={`lab__story ${s.id === story ? 'lab__story--on' : ''}`}
            onClick={() => choose(s.id)}>
            {s.title}
          </button>
        ))}
      </div>

      <div className="lab__frame">
        <div className="lab__main">
          <p className="lab__watch">{info.watch}</p>
          <div className="lab__diagram">
            <div className="node node--contractor">
              <span className="node__name">{NAMES.contractor}</span>
              <span className="node__state">
                {state.canceled ? 'Canceled' : state.bound ? 'Done' : state.settled ? (state.settled.complete ? 'Waiting for signatures' : 'Ended without everyone') : state.round ? `Round ${state.round}` : 'Ready'}
              </span>
              <span className="node__cost">{money(state.cost)}</span>
            </div>
            <Wires agents={state.agents} />
            {[...TRADES, ...Object.keys(SUPPLIERS)].map((id) => (
              <Node key={id} id={id} agent={state.agents[id]} selected={asked?.to === id} onSelect={openLast} />
            ))}
          </div>
          <Transport clock={clock} end={length} marks={turn !== null ? [turn] : []} label={info.title.toLowerCase()} />
          <div className="lab__outcome" aria-live="polite">
            {deciding ? (
              <div className="lab__sign">
                <p>
                  <strong>You are Priya Nair at the electrical contractor.</strong> Your agent wants to send a firm price of{' '}
                  {money(state.agents.electrical.cost)}. It can’t until you sign.
                </p>
                <div>
                  <button type="button" className="btn btn--primary btn--sm" onClick={() => decide('approve')}>
                    Sign {money(state.agents.electrical.cost)}
                  </button>
                  <button type="button" className="btn btn--ghost btn--sm" onClick={() => decide('reject')}>
                    Don’t sign
                  </button>
                </div>
              </div>
            ) : verdict ? (
              <p>{verdict}</p>
            ) : null}
          </div>
        </div>

        <div className="lab__side">
          {picked ? (
            <div className="lab__message">
              <div className="lab__message-head">
                <div role="group" aria-label="Which message">
                  {['request', 'response'].map((d) => (
                    <button
                      key={d}
                      type="button"
                      aria-pressed={picked.direction === d}
                      className={picked.direction === d ? 'on' : ''}
                      onClick={() => setPicked({...picked, direction: d})}>
                      {d === 'request' ? 'Request' : 'Response'}
                    </button>
                  ))}
                </div>
                <button type="button" onClick={() => setPicked(null)}>
                  Close
                </button>
              </div>
              <p>
                {NAMES[asked.by]} to {NAMES[asked.to].toLowerCase()}, as it went over the wire
              </p>
              <pre tabIndex={0}>
                {message
                  ? JSON.stringify(message, null, 2)
                  : wire?.failed
                    ? 'The messages could not be loaded. Close this and try again.'
                    : 'Loading…'}
              </pre>
            </div>
          ) : (
            <ol className="lab__log" ref={list} tabIndex={0} aria-label="Messages so far. Choose one to read it.">
              {state.log.map((e, i) => {
                const [text, detail] = describe(e);
                const readable = e.type === 'ask' || e.type === 'answer';
                const body = (
                  <>
                    <span>{text}</span>
                    {detail ? <span className="lab__detail">{detail}</span> : null}
                  </>
                );
                return (
                  <li key={`${e.type}-${e.id ?? i}`} className={`lab__line lab__line--${e.type} ${e.old ? 'lab__line--old' : ''}`}>
                    {readable ? (
                      <button type="button" onClick={() => open(e.id, e.type === 'ask' ? 'request' : 'response')}>
                        {body}
                      </button>
                    ) : (
                      <div>{body}</div>
                    )}
                  </li>
                );
              })}
            </ol>
          )}
        </div>
      </div>
      <p className="lab__note">
        This is a recording, not a mock-up: nine agents on taco-agent {SDK}, talking over HTTP, played at about half speed.
        The agents are short scripts with made-up prices, and no AI model is involved.{' '}
        <a href="https://github.com/pelles-ai/taco/blob/main/website/scripts/record-job.py" target="_blank" rel="noopener noreferrer">
          Record it yourself
        </a>
        .
      </p>
    </div>
  );
}
