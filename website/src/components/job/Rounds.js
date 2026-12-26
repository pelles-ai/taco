import {useState} from 'react';
import useBaseUrl from '@docusaurus/useBaseUrl';

import {RUNS, SDK, TRADES, needText, roundsOf} from '@site/src/lib/job';
import {NAMES, money} from '@site/src/lib/trades';

const total = (run) => money(RUNS[run].find((e) => e.type === 'settled').cost);

/** Four recordings of the same change. */
const STORIES = [
  {
    id: 'approved',
    title: 'everyone answers',
    end: `Six people approve their price, and ${total('approved')} is firm.`,
  },
  {
    id: 'quiet',
    title: 'plumbing goes quiet',
    end: `Plumbing is named as late and the job ends instead of hanging. ${total('quiet')} is marked incomplete, so nobody mistakes it for the total.`,
  },
  {
    id: 'revised',
    title: 'the drawing changes again',
    end: `Revision 5 comes out during round 2. Every price from revision 4 is thrown out and asked for again. The new total is ${total('revised')}.`,
  },
  {
    id: 'canceled',
    title: 'the job is canceled halfway',
    end: 'Everyone still working stops, including a supplier the general contractor never deals with. It learns that everything below it stopped, not who the supplier is.',
  },
];

const EMPTY = {
  late: 'No answer',
  stopped: 'Stopped',
  asked: 'Working',
  failed: 'No usable answer',
  'out-of-date': 'Out of date',
};
const upper = (s) => s.replace(/^a /, 'A ');

function Cell({trade, cell, old, open, onOpen}) {
  const why = cell.needs.length ? upper(needText(cell.needs[cell.needs.length - 1])) : 'A larger rooftop unit';
  const body = (
    <>
      <span className="cell__trade">{NAMES[trade]}</span>
      <span className="cell__why">{why}</span>
      <span className="cell__cost">{cell.state === 'answered' ? money(cell.cost) : EMPTY[cell.state]}</span>
    </>
  );
  const props = {
    className: `cell cell--${cell.state} ${old ? 'cell--old' : ''}`,
    style: {'--column': TRADES.indexOf(trade) + 2},
  };
  return onOpen ? (
    <button type="button" {...props} aria-expanded={open} onClick={onOpen}>
      {body}
    </button>
  ) : (
    <div {...props}>{body}</div>
  );
}

/** One request and its answer, as they went over the wire. */
function Message({trade, messages, failed, onClose}) {
  const [side, setSide] = useState('request');
  return (
    <div className="wire">
      <div className="wire__head">
        <div role="group" aria-label="Which message">
          {['request', 'response'].map((d) => (
            <button key={d} type="button" aria-pressed={side === d} onClick={() => setSide(d)}>
              {d === 'request' ? `To ${NAMES[trade].toLowerCase()}` : 'Its answer'}
            </button>
          ))}
        </div>
        <button type="button" onClick={onClose}>
          Close
        </button>
      </div>
      <pre tabIndex={0}>
        {failed
          ? 'The messages could not be loaded. Close this and try again.'
          : !messages
            ? 'Loading…'
            : messages[side]
              ? JSON.stringify(messages[side], null, 2)
              : 'No answer came back.'}
      </pre>
    </div>
  );
}

/** Trades across, rounds down. */
export function Sheet({rounds, picked, onOpen, message}) {
  return (
    <>
      <div className="rounds__heads" aria-hidden="true">
        {TRADES.map((id) => (
          <span key={id}>{NAMES[id]}</span>
        ))}
        <span>Total</span>
      </div>
      <ol className="rounds__list">
        {rounds.map((round, i) => (
          <li key={round.t} className={`round ${round.old ? 'round--old' : ''}`}>
            <h3 className="round__name">Round {i + 1}</h3>
            {TRADES.filter((id) => round.cells[id]).map((id) => (
              <Cell
                key={id}
                trade={id}
                cell={round.cells[id]}
                old={round.old}
                open={picked === round.cells[id].id}
                onOpen={onOpen ? () => onOpen(round.cells[id], id) : undefined}
              />
            ))}
            <p className="round__total">
              <span className="round__label">{round.old ? 'Old drawing' : 'Total'}</span>
              {money(round.cost)}
            </p>
            {Object.values(round.cells).some((c) => c.id === picked) ? message : null}
          </li>
        ))}
      </ol>
    </>
  );
}

export default function Rounds() {
  const [story, setStory] = useState(STORIES[0].id);
  const [picked, setPicked] = useState(null);
  const [wires, setWires] = useState({});
  const wireUrl = useBaseUrl('/data/job-wire/');
  const rounds = roundsOf(RUNS[story]);
  const info = STORIES.find((s) => s.id === story);
  // The full messages are only published for the runs that go wrong.
  const readable = story !== STORIES[0].id;
  const wire = wires[story];

  const choose = (id) => {
    setStory(id);
    setPicked(null);
  };
  const open = async (cell, trade) => {
    if (picked?.id === cell.id) {
      setPicked(null);
      return;
    }
    setPicked({id: cell.id, trade});
    if (wire && !wire.failed) return;
    let loaded = {failed: true};
    try {
      const response = await fetch(`${wireUrl}${story}.json`);
      if (response.ok) loaded = await response.json();
    } catch {
      // Shown as "could not be loaded".
    }
    setWires((before) => ({...before, [story]: loaded}));
  };

  return (
    <div className="rounds">
      <div className="rounds__pick" role="group" aria-label="What happens on the job">
        <span>Show me when</span>
        {STORIES.map((s) => (
          <button key={s.id} type="button" aria-pressed={s.id === story} onClick={() => choose(s.id)}>
            {s.title}
          </button>
        ))}
      </div>
      <Sheet
        rounds={rounds}
        picked={picked?.id}
        onOpen={readable ? open : undefined}
        message={
          picked ? (
            <Message
              key={picked.id}
              trade={picked.trade}
              messages={wire?.messages?.[picked.id]}
              failed={wire?.failed}
              onClose={() => setPicked(null)}
            />
          ) : null
        }
      />
      <p className="rounds__end" aria-live="polite">
        {info.end}
      </p>
      <p className="rounds__note">
        {readable ? 'Choose a price to read the messages behind it. ' : ''}
        This is a recording: nine scripted agents on taco-agent {SDK}, talking over HTTP. The prices are made up and no AI
        model is involved.{' '}
        <a href="https://github.com/pelles-ai/taco/blob/main/website/scripts/record-job.py" target="_blank" rel="noopener noreferrer">
          Record it yourself
        </a>
      </p>
    </div>
  );
}
