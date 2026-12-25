import {useEffect, useMemo, useRef, useState} from 'react';
import useBaseUrl from '@docusaurus/useBaseUrl';

import {NAMES, RUNS, TRADES, duration, eventTime, money, needText, stateAt, yourAgent} from '@site/src/lib/job';
import Transport from './Transport';
import useJobClock, {reducedMotion} from './useJobClock';

/** The visitor's trade when the page opens. */
export const FIRST = 'electrical';
const RUN = RUNS[`approve-${FIRST}`];

export const FIRST_COST = RUN.find((e) => e.type === 'answer' && e.to === 'mechanical').cost;
export const FINAL_COST = RUN.find((e) => e.type === 'settled').cost;

const STORY = [
  'Drawing M-201 changes: rooftop unit RTU-2 becomes a larger one. The mechanical contractor’s agent is asked first.',
  'The larger unit draws more power, weighs more and blocks six sprinkler heads. Three more companies are asked at once.',
  'The new feeder heats the electrical room, so mechanical is asked again. Reinforcing the joists opens a ceiling.',
  'Cooling that room needs a drain. The open ceiling puts four more sprinkler heads in the way.',
  'The drain has to go through the slab, so structural is asked again.',
];
const LAST = `What looked like ${money(FIRST_COST)} for one company is ${money(FINAL_COST)} across six.`;

/** These two stand to the left of what they name. */
const LEFT = ['electrical', 'plumbing'];

/**
 * Where each label stands around the building, and which of its sides the
 * leader line leaves from. ``b`` is the outline of the building.
 */
function placeLabels(b, room) {
  const w = b.right - b.left;
  const h = b.bottom - b.top;
  const column = b.right + 20;
  return {
    electrical: {right: b.left + w * 0.17, top: b.top - 26, width: 170},
    mechanical: {left: b.left + w * 0.7, top: b.top - 20, width: 190},
    structural: {left: column, top: b.top + h * 0.26, width: room - column},
    architectural: {left: column, top: b.top + h * 0.48, width: room - column},
    'fire-protection': {left: column, top: b.top + h * 0.7, width: room - column},
    plumbing: {right: b.left + w * 0.255, top: b.bottom - 53, width: 150},
  };
}

function Label({id, yours, deciding, agent, asks, refs}) {
  const open = asks.find((a) => a.to === id && !a.firm);
  const last = agent.work[agent.work.length - 1];
  const shown = yours || agent.state !== 'idle';
  return (
    <div
      ref={(el) => {
        refs.current[id] = el;
      }}
      className={`pin pin--${id} ${shown ? 'pin--shown' : ''} ${yours ? 'pin--yours' : ''} ${LEFT.includes(id) ? 'pin--left' : ''} ${open ? 'pin--open' : ''}`}>
      <svg className="pin__leader" aria-hidden="true">
        <polyline />
      </svg>
      <div className="pin__note">
        <span className="pin__name">{yours ? 'Your agent' : NAMES[id]}</span>
        {deciding ? (
          <>
            <span className="pin__what">Needs your approval</span>
            <span className="pin__cost">{money(agent.cost)}</span>
          </>
        ) : open ? (
          <span className="pin__what">
            {open.needs.length ? needText(open.needs[open.needs.length - 1]) : 'What does it take?'}
          </span>
        ) : last ? (
          <>
            <span className="pin__what">
              {last[1]}
              {agent.work.length > 1 ? `, +${agent.work.length - 1}\u00a0more` : ''}
            </span>
            <span className="pin__cost">{money(agent.cost)}</span>
          </>
        ) : yours ? (
          <span className="pin__what">{NAMES[id]}</span>
        ) : null}
      </div>
    </div>
  );
}

const ALT =
  'Exploded drawing of a two-storey building. A larger rooftop unit is set, and the feeder, joists, sprinkler heads, ceiling, drain and slab work it causes are added, each in the color of its trade.';

/** The finished drawing as a picture, for browsers that cannot draw it. */
function Still() {
  return <img className="job__still" src={useBaseUrl('/img/job-still.webp')} alt={ALT} loading="lazy" />;
}

/** ``children`` is what the page says beside the building. ``you`` is the visitor's trade. */
export default function HeroJob({you, onYou, children}) {
  const box = useRef(null);
  const canvas = useRef(null);
  const building = useRef(null);
  const labels = useRef({});
  const drag = useRef({yaw: 0, from: null});
  const [ready, setReady] = useState(false);
  const [flat, setFlat] = useState(false);
  const [yaw, setYaw] = useState(0);
  const [decision, setDecision] = useState(null);
  const run = RUNS[`${decision || 'approve'}-${you}`];
  const turn = eventTime(run, 'your-turn');
  const length = duration(run);
  // The recording waits for the visitor's decision.
  const clock = useJobClock({end: decision ? length : turn, box});
  const {t, play, seek} = clock;
  const state = useMemo(() => stateAt(run, t), [run, t]);
  const mine = yourAgent(run, you, t);
  const deciding = !decision && t >= turn;
  const rounds = useMemo(() => {
    const found = [];
    for (const e of run) {
      if (e.type === 'ask' && e.by === 'contractor' && !e.firm && !(e.t - found[found.length - 1] < 0.2)) found.push(e.t);
    }
    return found;
  }, [run]);

  const choose = (id) => {
    onYou(id);
    setDecision(null);
    seek(reducedMotion() ? eventTime(RUNS[`approve-${id}`], 'your-turn') : 0);
    if (!reducedMotion()) play();
  };
  const decide = (what) => {
    setDecision(what);
    if (reducedMotion()) seek(duration(RUNS[`${what}-${you}`]));
    else play();
  };
  const undecide = () => {
    setDecision(null);
    seek(turn);
  };
  const controls = {
    ...clock,
    // Nobody can skip past the decision.
    seek: (to) => seek(decision ? to : Math.min(to, turn)),
    restart() {
      setDecision(null);
      clock.restart();
    },
  };

  useEffect(() => {
    let gone = false;
    const turn = eventTime(RUN, 'your-turn');
    let observer;
    let places = null;
    const load = async () => {
      const {createBuilding, supported} = await import('./building');
      if (gone) return;
      if (!supported()) throw new Error('This browser has no WebGL 2');
      building.current = createBuilding(canvas.current, {
        onLabels(spots, sprinkler, outline) {
          // On a phone the labels stay on the drawing: there is no room around it.
          const around = window.innerWidth > 740;
          if (around && !places) {
            // A label may use half of the page's margin, not all of it.
            const edge = box.current.getBoundingClientRect().right - parseFloat(getComputedStyle(box.current).paddingRight) / 2;
            places = placeLabels(outline(), edge - canvas.current.getBoundingClientRect().left);
          }
          for (const id of TRADES) {
            const el = labels.current[id];
            if (!el) continue;
            const [x, y] = around && id === 'fire-protection' ? sprinkler : spots[id];
            el.style.transform = `translate(${x.toFixed(1)}px, ${y.toFixed(1)}px)`;
            if (!around) continue;
            const at = places[id];
            const toLeft = LEFT.includes(id);
            const dx = (toLeft ? at.right : at.left) - x;
            const dy = at.top - y;
            const shelf = toLeft ? 14 : -14;
            el.style.setProperty('--dx', `${dx.toFixed(1)}px`);
            el.style.setProperty('--dy', `${dy.toFixed(1)}px`);
            el.style.setProperty('--room', `${Math.floor(at.width)}px`);
            el.querySelector('polyline').setAttribute(
              'points',
              `${dx.toFixed(1)},${(dy + 11).toFixed(1)} ${(dx + shelf).toFixed(1)},${(dy + 11).toFixed(1)} 0,0`,
            );
          }
        },
      });
      observer = new ResizeObserver(() => {
        building.current?.resize();
        places = null;
        setYaw((v) => v + 1e-9); // draw again at the new size
      });
      observer.observe(canvas.current);
      setReady(true);
      if (reducedMotion()) seek(turn);
      else play();
    };
    // The words come first: fetch the drawing once the page has loaded and is idle.
    const later = window.requestIdleCallback || ((f) => setTimeout(f, 200));
    const start = () =>
      later(
        () =>
          load().catch(() => {
            if (gone) return;
            setFlat(true); // the finished drawing as a picture
            seek(turn);
          }),
        {timeout: 1500},
      );
    if (document.readyState === 'complete') start();
    else window.addEventListener('load', start, {once: true});
    return () => {
      gone = true;
      window.removeEventListener('load', start);
      observer?.disconnect();
      building.current?.dispose();
      building.current = null;
    };
  }, [play, seek]);

  useEffect(() => {
    building.current?.update(t, state, yaw + Math.sin(t / 3) * 0.05);
  }, [t, state, yaw, ready]);

  const story = state.settled ? LAST : STORY[Math.max(0, state.round - 1)];

  return (
    <>
      <div className="page job" ref={box}>
        <div className="job__copy">{children}</div>
        <div className={`job__scene ${ready ? 'job__scene--ready' : ''}`}>
          <canvas
            ref={canvas}
            className="job__canvas"
            role="img"
            aria-label={ALT}
            hidden={flat}
            onPointerDown={(e) => {
              drag.current = {yaw, from: e.clientX};
              e.currentTarget.setPointerCapture(e.pointerId);
            }}
            onPointerMove={(e) => {
              if (drag.current.from === null) return;
              const turned = drag.current.yaw - (e.clientX - drag.current.from) * 0.005;
              setYaw(Math.max(-0.7, Math.min(0.7, turned)));
            }}
            onPointerUp={() => {
              drag.current.from = null;
            }}
            onPointerCancel={() => {
              drag.current.from = null;
            }}
          />
          {flat ? <Still /> : null}
          <noscript>
            <Still />
          </noscript>
          <div className="job__pins" aria-hidden="true" hidden={flat}>
            {TRADES.map((id) => (
              <Label key={id} id={id} yours={id === you} deciding={deciding && id === you} agent={state.agents[id]} asks={Object.values(state.asks)} refs={labels} />
            ))}
          </div>
        </div>

        <div className="job__mine">
          <p className="job__now" aria-live="polite">
            <strong>Your agent</strong> {mine.text}
          </p>
          {deciding ? (
            <div className="job__sign">
              <button type="button" className="btn btn--black" onClick={() => decide('approve')}>
                Approve {money(state.agents[you].cost)}
              </button>
              <button type="button" className="btn btn--white" onClick={() => decide('reject')}>
                Don’t approve
              </button>
            </div>
          ) : (
            <p className="job__story">
              {story}
              {decision && t >= length ? (
                <button type="button" className="job__again" onClick={undecide}>
                  Decide again
                </button>
              ) : null}
            </p>
          )}
        </div>

        <div className="job__bar">
          <Transport clock={controls} end={length} marks={[...rounds, turn]} label="the recorded job" />
          <p className="job__sum">
            {state.bound?.complete ? 'Firm total' : state.bound ? 'Not firm' : state.settled ? 'Estimate' : 'So far'}{' '}
            <strong>{money(state.cost)}</strong>
          </p>
        </div>
      </div>

      <fieldset className="seat">
        <legend className="page">Your agent’s trade</legend>
        {TRADES.map((id) => (
          <label key={id} className={`seat__trade ${id === you ? 'seat__trade--on' : ''}`} style={{'--own': `var(--${id})`}}>
            <input type="radio" name="trade" value={id} checked={id === you} onChange={() => choose(id)} />
            {NAMES[id]}
          </label>
        ))}
      </fieldset>
    </>
  );
}
