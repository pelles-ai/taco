import {useEffect, useRef, useState} from 'react';

import {Still, curve} from '@site/src/components/dusk/Stage';
import {SUPPLIERS, TRADES} from '@site/src/lib/job';
import {NAMES, money} from '@site/src/lib/trades';

const AGENTS = ['contractor', ...TRADES, ...Object.keys(SUPPLIERS)];
const WIRES = [...TRADES.map((id) => ['contractor', id]), ...Object.entries(SUPPLIERS).map(([id, by]) => [by, id])];
/** The camera stop of the homepage that shows the whole site and the suppliers beside it. */
const VIEW = 12;

const SAYS = {
  asked: 'Working',
  quiet: 'No answer yet',
  late: 'No answer',
  stopped: 'Stopped',
  failed: 'Not usable',
  'out-of-date': 'Out of date',
};

/** The building at dusk, lit by the job that is running. It only shows; the controls are in the page. */
export default function JobStage({agents, started, dark}) {
  const box = useRef(null);
  const canvas = useRef(null);
  const marks = useRef({});
  const wires = useRef({});
  const job = useRef(null);
  const wake = useRef(() => {});
  const [ready, setReady] = useState(false);

  const lit = dark ? [] : TRADES.filter((id) => agents[id].state === 'answered');
  job.current = {lit, started, work: dark ? 0.02 : started ? 0.12 + 0.88 * (lit.length / TRADES.length) : 0.5};

  useEffect(() => wake.current(), [agents, started, dark]);

  useEffect(() => {
    const calm = window.matchMedia('(prefers-reduced-motion: reduce)');
    let scene = null;
    let gone = false;
    let seen = true;
    let running = 0;
    let last = 0;
    let slow = 0;

    const place = () => {
      const width = box.current.clientWidth;
      for (const [id, el] of Object.entries(marks.current)) {
        if (!el) continue;
        const [x, y] = scene.spot(id);
        const label = el.firstElementChild.offsetWidth;
        el.toggleAttribute('data-left', (id === 'mechanical' && x > label + 8) || x + label > width - 8);
        el.style.transform = `translate(${x.toFixed(1)}px, ${y.toFixed(1)}px)`;
      }
      for (const [from, to] of WIRES) {
        const d = curve(scene.spot(from), scene.spot(to), 0.22);
        for (const path of wires.current[to]?.children ?? []) path.setAttribute('d', d);
      }
    };
    const step = (time) => {
      running = 0;
      // React takes the page away a moment before it runs the cleanup below.
      if (gone || !box.current || !scene || !seen) {
        last = 0;
        return;
      }
      scene.show(job.current);
      if (calm.matches) {
        scene.jump();
      } else {
        const dt = last ? (time - last) / 1000 : 0.016;
        // A machine that cannot keep up gets fewer pixels, not a slower picture.
        slow = last && dt > 0.026 ? slow + 1 : Math.max(0, slow - 1);
        if (slow > 25) {
          slow = 0;
          scene.lighten();
        }
        scene.frame(Math.min(0.05, dt));
        running = requestAnimationFrame(step);
      }
      last = time;
      place();
    };
    wake.current = () => {
      if (!running && !gone) running = requestAnimationFrame(step);
    };
    const load = async () => {
      try {
        const {createScene} = await import('../dusk/scene');
        if (gone) return;
        scene = createScene(canvas.current);
      } catch {
        return; // The still picture stays.
      }
      scene.goTo(VIEW);
      scene.show(job.current);
      scene.jump();
      setReady(true);
      wake.current();
    };
    load();

    const size = new ResizeObserver(() => {
      scene?.resize();
      wake.current();
    });
    size.observe(box.current);
    const sight = new IntersectionObserver(([entry]) => {
      seen = entry.isIntersecting;
      if (seen) wake.current();
    });
    sight.observe(box.current);
    const lost = (e) => {
      e.preventDefault();
      scene = null;
      setReady(false);
    };
    const el = canvas.current;
    el.addEventListener('webglcontextlost', lost);
    return () => {
      gone = true;
      cancelAnimationFrame(running);
      size.disconnect();
      sight.disconnect();
      el.removeEventListener('webglcontextlost', lost);
      scene?.dispose();
    };
  }, []);

  return (
    <div className="stage stage--job" ref={box} aria-hidden="true">
      <Still />
      <canvas ref={canvas} className={`stage__canvas ${ready ? 'stage__canvas--on' : ''}`} />
      <div className="stage__shade" />
      <div className={`stage__marks ${ready ? 'stage__marks--on' : ''}`}>
        <svg className="wires">
          {WIRES.map(([, id]) => (
            <g
              key={id}
              ref={(el) => {
                wires.current[id] = el;
              }}
              className={`wire ${['asked', 'quiet'].includes(agents[id].state) ? 'wire--on' : ''} ${agents[id].state === 'quiet' ? 'wire--quiet' : ''}`}>
              <path />
              <path className="wire__word" pathLength="100" />
            </g>
          ))}
        </svg>
        {AGENTS.map((id) => {
          const a = agents[id];
          const state = a?.state ?? 'idle';
          const supplier = id in SUPPLIERS;
          const on = !supplier || state === 'asked';
          return (
            <div
              key={id}
              ref={(el) => {
                marks.current[id] = el;
              }}
              className={`mark mark--job mark--${state} ${on ? 'mark--on' : ''}`}>
              <p>
                {NAMES[id]}
                {a && !supplier && state !== 'idle' ? (
                  <b>{['answered', 'old'].includes(state) ? money(a.cost) : SAYS[state]}</b>
                ) : null}
              </p>
            </div>
          );
        })}
      </div>
    </div>
  );
}
