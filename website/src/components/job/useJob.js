import {useCallback, useEffect, useRef, useState} from 'react';
import useBaseUrl from '@docusaurus/useBaseUrl';
import useDocusaurusContext from '@docusaurus/useDocusaurusContext';

import {command, halt, program} from '@site/src/lib/break-job';
import {STAGE_TEXT, startRuntime, stopRuntime} from '@site/src/lib/python';

/**
 * One job of real TACO agents, running in the visitor's browser.
 *
 * `phase` is idle, starting, running or over. `acts` is what was done to it,
 * and when, so the same job can be broken the same way again.
 */
export default function useJob(initial) {
  const {siteConfig} = useDocusaurusContext();
  const {sdkVersion, pyodideIndexUrl} = siteConfig.customFields;
  const sourceUrl = useBaseUrl('/data/break-the-job.py');
  const [phase, setPhase] = useState('idle');
  const [note, setNote] = useState('');
  const [error, setError] = useState(null);
  const [events, setEvents] = useState([]);
  const [acts, setActs] = useState(initial);
  const [sdk, setSdk] = useState(sdkVersion);
  const live = useRef({run: 0, timers: [], zero: 0, on: false, next: null});

  const send = (code, id) => startRuntime(sdkVersion, pyodideIndexUrl).worker.postMessage({type: 'run', id, code});
  const quiet = () => {
    live.current.timers.forEach(clearTimeout);
    live.current.timers = [];
  };

  const start = useCallback(
    async ({shared, deadline, script}) => {
      const here = live.current;
      here.run += 1;
      const run = here.run;
      quiet();
      setError(null);
      setEvents([]);
      setActs(script);
      setPhase('starting');
      try {
        const rt = startRuntime(sdkVersion, pyodideIndexUrl);
        rt.handler = (msg) => {
          if (msg.type === 'status') setNote(STAGE_TEXT[msg.stage]);
        };
        setNote(rt.info ? '' : 'Starting Python');
        const [response] = await Promise.all([fetch(sourceUrl), rt.ready]);
        if (!response.ok) throw new Error(`The job could not be loaded (${response.status}).`);
        const source = await response.text();
        if (here.run !== run) return;
        setSdk(rt.info.version);
        rt.handler = (msg) => {
          if (typeof msg === 'string') {
            const event = JSON.parse(msg);
            if (event.type === 'start') {
              here.zero = performance.now();
              here.on = true;
              setPhase('running');
              here.timers = script
                .filter((a) => a.t)
                .map((a) => setTimeout(() => here.on && send(command(a), 'act'), a.t * 1000));
            }
            setEvents((before) => [...before, event]);
          } else if (msg.type === 'done' && msg.id === run) {
            here.on = false;
            quiet();
            if (!msg.ok) setError(`The job stopped with an error: ${msg.text.split('\n').pop()}`);
            setPhase('over');
            here.next?.();
            here.next = null;
          } else if (msg.type === 'fatal' || (msg.type === 'done' && !msg.ok && here.on)) {
            setError(msg.text);
          }
        };
        send(program(source, {shared, deadline, acts: script}), run);
      } catch (err) {
        if (here.run !== run) return;
        stopRuntime();
        setError(`Python could not start: ${err.message} This page needs cdn.jsdelivr.net and pypi.org. Check your connection and try again.`);
        setPhase('idle');
      }
    },
    [sdkVersion, pyodideIndexUrl, sourceUrl],
  );

  /** Does something to the job that is running. */
  const act = (what) => {
    const here = live.current;
    if (!here.on) return;
    const done = {...what, t: Math.max(0.1, Math.round((performance.now() - here.zero) / 100) / 10)};
    send(command(done), 'act');
    setActs((before) => [...before.filter((a) => a.t <= done.t), done]);
    // What was still to come from a link no longer applies: the visitor took over.
    quiet();
  };

  /** Ends the run, also one that waits forever, and then calls `next`. */
  const stop = (next) => {
    const here = live.current;
    quiet();
    if (!here.on) {
      next?.();
      return;
    }
    here.next = next;
    send(halt, 'act');
  };

  const clear = () => {
    setEvents([]);
    setActs([]);
    setError(null);
    setPhase('idle');
  };

  // Another page may use the same Python next, so nothing is left running in it.
  useEffect(() => {
    const here = live.current;
    return () => {
      here.run += 1;
      here.timers.forEach(clearTimeout);
      if (here.on) stopRuntime();
      here.on = false;
    };
  }, []);

  return {phase, note, error, events, acts, setActs, sdk, start, act, stop, clear};
}
