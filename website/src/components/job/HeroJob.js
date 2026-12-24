import {useEffect, useMemo, useRef, useState} from 'react';
import {useColorMode} from '@docusaurus/theme-common';
import useBaseUrl from '@docusaurus/useBaseUrl';

import {NAMES, RUNS, TRADES, eventTime, money, needText, stateAt} from '@site/src/lib/job';
import Transport from './Transport';
import useJobClock, {reducedMotion} from './useJobClock';

const RUN = RUNS.approve;
/** The hero shows the rounds. Signing the firm prices is the visitor's part, further down. */
const END = eventTime(RUN, 'settled');

export const FIRST_COST = RUN.find((e) => e.type === 'answer' && e.to === 'mechanical').cost;
export const FINAL_COST = RUN.find((e) => e.type === 'settled').cost;

const STORY = [
  'Drawing M-201 changes: rooftop unit RTU-2 becomes a larger one. The mechanical contractor’s agent is asked first.',
  'The larger unit draws more power, weighs more and blocks six sprinkler heads. Three more companies are asked at once.',
  'The new feeder heats the electrical room, so mechanical is asked again. Reinforcing the joists opens a ceiling.',
  'Cooling that room needs a drain. The open ceiling puts four more sprinkler heads in the way.',
  'The drain has to go through the slab, so structural is asked again.',
];
const LAST = `Nothing is left to ask. What looked like ${money(FIRST_COST)} for one company is ${money(FINAL_COST)} across six.`;

function Label({id, agent, asks, refs}) {
  const open = asks.find((a) => a.to === id && !a.firm);
  const last = agent.work[agent.work.length - 1];
  const shown = agent.state !== 'idle';
  return (
    <div
      ref={(el) => {
        refs.current[id] = el;
      }}
      className={`pin pin--${id} ${shown ? 'pin--shown' : ''} ${open ? 'pin--open' : ''}`}>
      <div className="pin__note">
        <span className="pin__name">{NAMES[id]}</span>
        {open ? (
          <span className="pin__what">
            {open.needs.length ? needText(open.needs[open.needs.length - 1]) : 'What does it take?'}
          </span>
        ) : last ? (
          <>
            <span className="pin__what">{last[1]}</span>
            <span className="pin__cost">{money(agent.cost)}</span>
          </>
        ) : null}
      </div>
    </div>
  );
}

const ALT =
  'Exploded drawing of a two-storey building. A larger rooftop unit is set, and the feeder, joists, sprinkler heads, ceiling, drain and slab work it causes are added in gold.';

/** The finished drawing as a picture, for browsers that cannot draw it. */
function Still() {
  const light = useBaseUrl('/img/job-light.webp');
  const dark = useBaseUrl('/img/job-dark.webp');
  return (
    <>
      <img className="job__still job__still--light" src={light} alt={ALT} loading="lazy" />
      <img className="job__still job__still--dark" src={dark} alt={ALT} loading="lazy" />
    </>
  );
}

export default function HeroJob() {
  const box = useRef(null);
  const canvas = useRef(null);
  const building = useRef(null);
  const labels = useRef({});
  const drag = useRef({yaw: 0, from: null});
  const [ready, setReady] = useState(false);
  const [flat, setFlat] = useState(false);
  const [yaw, setYaw] = useState(0);
  const {colorMode} = useColorMode();
  const clock = useJobClock({end: END, box});
  const {t, play, seek} = clock;
  const state = useMemo(() => stateAt(RUN, t), [t]);
  const rounds = useMemo(() => {
    const found = [];
    for (const e of RUN) {
      if (e.type === 'ask' && e.by === 'contractor' && !e.firm && !(e.t - found[found.length - 1] < 0.2)) found.push(e.t);
    }
    return found;
  }, []);

  useEffect(() => {
    let gone = false;
    let observer;
    const load = async () => {
      const {createBuilding, supported} = await import('./building');
      if (gone) return;
      if (!supported()) throw new Error('This browser has no WebGL 2');
      building.current = createBuilding(canvas.current, {
        onLabels(spots) {
          for (const [id, [x, y]] of Object.entries(spots)) {
            const el = labels.current[id];
            if (el) el.style.transform = `translate(${x.toFixed(1)}px, ${y.toFixed(1)}px)`;
          }
        },
      });
      observer = new ResizeObserver(() => {
        building.current?.resize();
        setYaw((v) => v + 1e-9); // draw again at the new size
      });
      observer.observe(canvas.current);
      setReady(true);
      if (reducedMotion()) seek(END);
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
            seek(END);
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
    // Docusaurus switches the attribute first and tells React afterwards.
    building.current?.theme();
    building.current?.update(t, state, yaw + Math.sin(t / 3) * 0.05);
  }, [t, state, yaw, ready, colorMode]);

  const settled = Boolean(state.settled);
  const story = settled ? LAST : STORY[Math.max(0, state.round - 1)];

  return (
    <div className="job" ref={box}>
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
            <Label key={id} id={id} agent={state.agents[id]} asks={Object.values(state.asks)} refs={labels} />
          ))}
        </div>
      </div>

      <div className="job__block">
        <div className="job__sheet">
          <strong>M-201</strong>
          <span>Revision 4</span>
        </div>
        <p className="job__story">{story}</p>
        <dl className="job__facts">
          <div>
            <dt>Round</dt>
            <dd>{Math.max(1, state.round)}</dd>
          </div>
          <div>
            <dt>Companies</dt>
            <dd>{Math.max(1, state.companies)}</dd>
          </div>
          <div className="job__total">
            <dt>{settled ? 'Total' : 'So far'}</dt>
            <dd>{money(state.cost)}</dd>
          </div>
        </dl>
        <Transport clock={clock} end={END} marks={rounds} label="the recorded job" />
      </div>
    </div>
  );
}
