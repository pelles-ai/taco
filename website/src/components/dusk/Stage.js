import {useEffect, useRef, useState} from 'react';
import useBaseUrl from '@docusaurus/useBaseUrl';

import {PRICES, SAID, STEPS} from '@site/src/data/home-story';
import {ROUTE, TOOLS} from '@site/src/data/lesson';
import {NAMES, money} from '@site/src/lib/trades';

const PHONE = 800;
const TRADES = Object.keys(PRICES);
const SPEAKERS = ['contractor', 'mechanical', 'electrical'];
const LAST = STEPS.length;

/** The stops of the lesson, counted from the last step of the job. */
const [ONE, BELT, PAIR, MESSAGE, SWARM, RECAP] = [2, 3, 4, 5, 6, 7].map((n) => LAST + n);
const AGENTS = ['contractor', ...TRADES, 'air-unit-supplier', 'switchgear-supplier'];
const SPOKEN_NAMES = {contractor: 'General contractor’s agent', electrical: 'Electrician’s agent'};
const ON_STAGE = {[ONE]: ['electrical'], [BELT]: ['electrical'], [PAIR]: ['contractor', 'electrical'], [SWARM]: AGENTS};

/** The agents the words are about keep their names on a phone; the others become points. */
const ALWAYS_NAMED = ['contractor', 'mechanical', 'electrical'];

/** One wire for each pair that talked, however often it did, with the round of its first question. */
const WIRES = Object.values(
  ROUTE.reduce((wires, [round, from, to]) => {
    const key = `${from}>${to}`;
    wires[key] = {key, from, to, round: wires[key]?.round ?? round, times: (wires[key]?.times ?? 0) + 1};
    return wires;
  }, {}),
);
const TWICE = WIRES.filter((w) => w.times > 1).map((w) => w.to);
/** Where the tools hang under their agent, in CSS pixels on a wide window. */
const HANG = [[-150, 128], [6, 178], [160, 128]];

/** A wire from one point to another, hanging up or down by ``bend`` of its length. */
export function curve([x1, y1], [x2, y2], bend) {
  const lift = Math.hypot(x2 - x1, y2 - y1) * bend;
  return `M${x1.toFixed(1)} ${y1.toFixed(1)}Q${((x1 + x2) / 2).toFixed(1)} ${(Math.min(y1, y2) - lift).toFixed(1)} ${x2.toFixed(1)} ${y2.toFixed(1)}`;
}

/** The price of a trade once step ``step`` has happened, the one it replaces, and whether it is new in that step. */
function priceAt(id, step) {
  let found = null;
  for (const [given, cost] of Object.entries(PRICES[id])) {
    if (Number(given) <= step) found = {cost, was: found?.cost, fresh: Number(given) === step};
  }
  return found;
}

/** How far down the story the page is: 0 on the first screen, 3.5 between steps 3 and 4. */
function readStop(sections) {
  const middle = window.innerHeight / 2;
  let stop = 0;
  sections.forEach((section, i) => {
    const {top, height} = section.getBoundingClientRect();
    const passed = (middle - top) / height + 0.5;
    if (passed > 0) stop = Math.max(stop, i + Math.min(1, passed));
  });
  return stop;
}

/** Adds up to the new total instead of jumping to it. */
export function Total({value}) {
  const el = useRef(null);
  const shown = useRef(0);
  useEffect(() => {
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) shown.current = value;
    let last = performance.now();
    let frame = requestAnimationFrame(function step(now) {
      const by = Math.min(1, ((now - last) / 1000) * 6);
      last = now;
      shown.current += (value - shown.current) * by;
      if (Math.abs(value - shown.current) < 60) shown.current = value;
      if (el.current) el.current.textContent = money(shown.current);
      if (shown.current !== value) frame = requestAnimationFrame(step);
    });
    return () => cancelAnimationFrame(frame);
  }, [value]);
  return <strong ref={el}>$0</strong>;
}

/** The building at dusk, drawn ahead of time: seen first, and all there is without WebGL. */
export function Still() {
  return (
    <picture>
      <source media={`(max-width: ${PHONE}px)`} srcSet={useBaseUrl('/img/dusk-phone.webp')} />
      <img className="stage__still" src={useBaseUrl('/img/dusk.webp')} alt="" fetchPriority="high" />
    </picture>
  );
}

/**
 * What stands behind the page: the job site, the price each company has given
 * and the running total. It follows the elements marked `data-stop`, and rests
 * once the one marked `data-stage-end` has covered it.
 */
export default function Stage({approved}) {
  const canvas = useRef(null);
  const marks = useRef({});
  const wires = useRef({});
  const wake = useRef(() => {});
  const isApproved = useRef(approved);
  const [ready, setReady] = useState(false);
  const [stop, setStop] = useState(0);
  const [spoken, setSpoken] = useState(0);

  useEffect(() => {
    isApproved.current = approved;
    wake.current();
  }, [approved]);

  useEffect(() => {
    const sections = [...document.querySelectorAll('[data-stop]')];
    const end = document.querySelector('[data-stage-end]');
    const calm = window.matchMedia('(prefers-reduced-motion: reduce)');
    let scene = null;
    let gone = false;
    let running = 0;
    let last = 0;
    let slow = 0;
    let counted = 0;

    document.documentElement.dataset.story = 'on';

    // What an agent says must not run off the side of a phone.
    const measure = () => {
      for (const [key, el] of Object.entries(marks.current)) {
        if (el && key.startsWith('say-')) {
          el.dataset.width = Math.max(...[...el.children].map((c) => c.offsetLeft + c.offsetWidth));
        }
      }
    };
    const place = () => {
      for (const [key, el] of Object.entries(marks.current)) {
        if (!el) continue;
        const speech = key.startsWith('say-');
        if (key.startsWith('tool-')) {
          const [x, y] = toolAt(Number(key.slice(5)));
          el.style.transform = `translate(${x.toFixed(1)}px, ${y.toFixed(1)}px)`;
          continue;
        }
        let [x, y] = scene.spot(key.replace(/^(say|agent)-/, ''));
        if (speech) {
          x = Math.max(8, Math.min(x, window.innerWidth - el.dataset.width - 8));
        } else {
          // A label opens to the right of its point. Mechanical opens to the left, away from
          // structural beside it, and so does one with no room on the right.
          const width = el.firstElementChild.offsetWidth;
          x = Math.min(x, window.innerWidth - 12);
          const left = (key.endsWith('mechanical') && x - width > 8) || x + width > window.innerWidth - 8;
          el.toggleAttribute('data-left', left);
        }
        el.style.transform = `translate(${x.toFixed(1)}px, ${y.toFixed(1)}px)`;
      }
      for (const {key, from, to} of WIRES) draw(key, curve(scene.spot(from), scene.spot(to), 0.22));
      TOOLS.forEach((tool, i) => draw(tool, curve(scene.spot('electrical'), toolAt(i), -0.05)));
    };
    const draw = (key, d) => {
      for (const path of wires.current[key]?.children ?? []) path.setAttribute('d', d);
    };
    const toolAt = (i) => {
      const [x, y] = scene.spot('electrical');
      const size = Math.max(0.68, Math.min(1, window.innerWidth / 1200));
      return [x + HANG[i][0] * size, y + HANG[i][1] * size];
    };

    /** A machine that cannot keep up gets fewer pixels, not a slower picture. */
    const watchSpeed = (dt) => {
      counted += 1;
      if (counted < 20) return;
      slow = dt > 0.026 ? slow + 1 : Math.max(0, slow - 1);
      if (slow > 25) {
        counted = 0;
        slow = 0;
        scene.lighten();
      }
    };

    const step = (time) => {
      running = 0;
      const at = readStop(sections);
      sections.forEach((section, i) => {
        section.toggleAttribute('data-on', Math.round(at) === i + 1);
      });
      setStop(Math.round(at));
      const covered = end.getBoundingClientRect().top <= 0;
      if (scene && !covered) {
        scene.goTo(at);
        scene.approve(isApproved.current);
        if (calm.matches) {
          scene.goTo(Math.round(at));
          scene.jump();
        } else {
          const dt = last ? (time - last) / 1000 : 0.016;
          if (last) watchSpeed(dt);
          scene.frame(Math.min(0.05, dt));
        }
        place();
      }
      last = time;
      if (scene && !covered && !calm.matches) running = requestAnimationFrame(step);
      else last = 0;
    };
    wake.current = () => {
      if (!running && !gone) running = requestAnimationFrame(step);
    };
    const resize = () => {
      scene?.resize();
      measure();
      wake.current();
    };
    const point = (e) => {
      if (e.pointerType === 'mouse') scene?.point(e.clientX / window.innerWidth - 0.5, e.clientY / window.innerHeight - 0.5);
    };

    // The words and the picture come first; the 3D follows once the page is idle.
    const load = async () => {
      try {
        const {createScene} = await import('./scene');
        if (gone) return;
        scene = createScene(canvas.current);
      } catch {
        return; // The still picture stays.
      }
      measure();
      wake.current();
      setReady(true);
    };
    const later = window.requestIdleCallback || ((f) => setTimeout(f, 200));
    const start = () => later(load, {timeout: 1500});
    if (document.readyState === 'complete') start();
    else window.addEventListener('load', start, {once: true});

    const lost = (e) => {
      e.preventDefault();
      scene = null;
      setReady(false);
    };
    const el = canvas.current;
    el.addEventListener('webglcontextlost', lost);
    window.addEventListener('scroll', wake.current, {passive: true});
    window.addEventListener('resize', resize);
    window.addEventListener('pointermove', point, {passive: true});
    const {current: wakeNow} = wake;
    wakeNow();
    return () => {
      gone = true;
      cancelAnimationFrame(running);
      delete document.documentElement.dataset.story;
      el.removeEventListener('webglcontextlost', lost);
      window.removeEventListener('load', start);
      window.removeEventListener('scroll', wakeNow);
      window.removeEventListener('resize', resize);
      window.removeEventListener('pointermove', point);
      scene?.dispose();
    };
  }, []);

  // Labels change with the stop, and a page at rest has to place the new ones.
  useEffect(() => wake.current(), [stop]);

  // The three agents on the first screen speak one after the other.
  useEffect(() => {
    if (!ready || spoken >= SAID.length) return undefined;
    const quick = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    const timer = setTimeout(() => setSpoken(quick ? SAID.length : spoken + 1), quick ? 0 : spoken ? 1500 : 700);
    return () => clearTimeout(timer);
  }, [ready, spoken]);

  const step = Math.min(stop, LAST);
  const told = stop > LAST;
  const now = STEPS[Math.max(0, step - 1)];
  const keep = (key) => (el) => {
    marks.current[key] = el;
  };
  const keepWire = (key) => (el) => {
    wires.current[key] = el;
  };
  const present = ON_STAGE[stop] || [];
  const reading = stop === MESSAGE || stop === RECAP;

  return (
    <>
      <div className={`stage ${stop ? 'stage--story' : ''} ${reading ? 'stage--reading' : ''}`} aria-hidden="true">
        <Still />
        <canvas ref={canvas} className={`stage__canvas ${ready ? 'stage__canvas--on' : ''}`} />
        <div className="stage__shade" />
        <div className={`stage__marks ${ready ? 'stage__marks--on' : ''}`}>
          <svg className="wires">
            {WIRES.map(({key, round}) => (
              <g
                key={key}
                ref={keepWire(key)}
                className={`wire ${stop === SWARM || (stop === PAIR && key === 'contractor>electrical') ? 'wire--on' : ''}`}
                style={{'--round': stop === SWARM ? round - 1 : 0}}>
                <path />
                <path className="wire__word" pathLength="100" />
              </g>
            ))}
            {TOOLS.map((tool) => (
              <g key={tool} ref={keepWire(tool)} className={`wire wire--tool ${stop === BELT ? 'wire--on' : ''}`}>
                <path />
                <path className="wire__word" pathLength="100" />
              </g>
            ))}
          </svg>
          {AGENTS.map((id) => (
            <div
              key={id}
              ref={keep(`agent-${id}`)}
              className={`mark mark--agent ${ALWAYS_NAMED.includes(id) ? '' : 'mark--extra'} ${present.includes(id) ? 'mark--on' : ''} ${stop === SWARM ? '' : 'mark--fresh'}`}>
              <p>
                {stop === SWARM ? NAMES[id] : SPOKEN_NAMES[id]}
                {stop === SWARM && TWICE.includes(id) ? <small>asked twice</small> : null}
                {stop === ONE && id === 'electrical' ? <small>Its job: price 84 amps of power</small> : null}
              </p>
            </div>
          ))}
          {TOOLS.map((tool, i) => (
            <div key={tool} ref={keep(`tool-${i}`)} className={`tool ${stop === BELT ? 'tool--on' : ''}`}>
              <p>{tool}</p>
            </div>
          ))}
          {TRADES.map((id) => {
            const price = priceAt(id, step);
            const shown = price && stop <= LAST + 1;
            return (
              <div
                key={id}
                ref={keep(id)}
                className={`mark ${shown ? 'mark--on' : ''} ${price?.fresh ? 'mark--fresh' : ''}`}>
                <p>
                  {NAMES[id]}
                  {price?.fresh && price.was ? <s>{money(price.was)}</s> : null}
                  <b>{price ? money(price.cost) : ''}</b>
                </p>
              </div>
            );
          })}
          {SAID.map((line, i) => (
            <div
              key={line.text}
              ref={keep(`say-${SPEAKERS[i]}`)}
              className={`say ${stop === 0 && spoken > i ? 'say--on' : ''}`}>
              <p>{line.text}</p>
              <span>{line.who}</span>
            </div>
          ))}
        </div>
      </div>
      <div className={`tally ${step && !told ? 'tally--on' : ''}`} aria-hidden="true">
        <span>{now.who}</span>
        <Total value={step ? now.total : 0} />
      </div>
    </>
  );
}

/** The new prices of a step in words, for people who cannot see them on the building. */
export function StepPrices({step}) {
  const fresh = TRADES.map((id) => [id, priceAt(id, step)]).filter(([, price]) => price?.fresh);
  return (
    <p className="sr-only">
      {fresh.map(([id, {cost, was}]) => `${NAMES[id]}: ${money(cost)}${was ? `, up from ${money(was)}` : ''}. `)}
      Total so far: {money(STEPS[step - 1].total)}.
    </p>
  );
}
