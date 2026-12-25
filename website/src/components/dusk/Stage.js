import {useEffect, useRef, useState} from 'react';
import useBaseUrl from '@docusaurus/useBaseUrl';

import {PRICES, SAID, STEPS} from '@site/src/data/home-story';
import {NAMES, money} from '@site/src/lib/trades';

const PHONE = 800;
const TRADES = Object.keys(PRICES);
const SPEAKERS = ['contractor', 'mechanical', 'electrical'];
const LAST = STEPS.length;

/** The price of a trade once step ``step`` has happened, and whether it is new in that step. */
function priceAt(id, step) {
  let found = null;
  for (const [given, cost] of Object.entries(PRICES[id])) {
    if (Number(given) <= step) found = {cost, fresh: Number(given) === step};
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
function Total({value}) {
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
function Still() {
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
        let [x, y] = scene.spot(speech ? key.slice(4) : key);
        if (speech) {
          x = Math.max(8, Math.min(x, window.innerWidth - el.dataset.width - 8));
        } else {
          // A label opens to the right of its point. Mechanical opens to the left, away from
          // structural beside it, and so does one with no room on the right.
          const width = el.firstElementChild.offsetWidth;
          x = Math.min(x, window.innerWidth - 12);
          const left = (key === 'mechanical' && x - width > 8) || x + width > window.innerWidth - 8;
          el.toggleAttribute('data-left', left);
        }
        el.style.transform = `translate(${x.toFixed(1)}px, ${y.toFixed(1)}px)`;
      }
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

  return (
    <>
      <div className={`stage ${stop ? 'stage--story' : ''}`} aria-hidden="true">
        <Still />
        <canvas ref={canvas} className={`stage__canvas ${ready ? 'stage__canvas--on' : ''}`} />
        <div className="stage__shade" />
        <div className={`stage__marks ${ready ? 'stage__marks--on' : ''}`}>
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
      {fresh.map(([id, {cost}]) => `${NAMES[id]}: ${money(cost)}. `)}
      Total so far: {money(STEPS[step - 1].total)}.
    </p>
  );
}
