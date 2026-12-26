import {useCallback, useEffect, useRef, useState} from 'react';
import useDocusaurusContext from '@docusaurus/useDocusaurusContext';
import {PRESETS, PYODIDE_VERSION} from '@site/src/data/playground-presets';
import {STAGE_TEXT, currentRuntime, startRuntime, stopRuntime} from '@site/src/lib/python';

/** Runs the real taco-agent package in the browser: see src/lib/python.js. */

// Output kept on screen. A print loop can produce output faster than anyone
// can read it, and an unbounded list slows the page to a halt.
const MAX_OUTPUT_LINES = 2000;
const MAX_OUTPUT_CHARS = 200000;
const TRIM_NOTE = {stream: 'err', text: '… earlier output trimmed', trimmed: true};

function capOutput(lines) {
  let chars = 0;
  let start = lines.length;
  while (start > 0 && lines.length - start < MAX_OUTPUT_LINES) {
    const next = chars + lines[start - 1].text.length;
    if (next > MAX_OUTPUT_CHARS) break;
    chars = next;
    start -= 1;
  }
  if (start === 0) return lines;
  const kept = lines.slice(start).filter((l) => !l.trimmed);
  if (!kept.length) {
    // A single chunk larger than the cap: keep its end.
    const last = lines[lines.length - 1];
    kept.push({...last, text: last.text.slice(-MAX_OUTPUT_CHARS)});
  }
  return [TRIM_NOTE, ...kept];
}

export default function Playground() {
  const {siteConfig} = useDocusaurusContext();
  const {sdkVersion} = siteConfig.customFields;
  const indexURL = siteConfig.customFields.pyodideIndexUrl;

  const [presetId, setPresetId] = useState(PRESETS[0].id);
  const [codes, setCodes] = useState(() => Object.fromEntries(PRESETS.map((p) => [p.id, p.code])));
  const [output, setOutput] = useState([]);
  const [phase, setPhase] = useState('idle'); // idle | booting | running
  const [stage, setStage] = useState(null);
  const [info, setInfo] = useState(() => currentRuntime()?.info ?? null);
  const [lastRun, setLastRun] = useState(null);
  const [bootFailed, setBootFailed] = useState(false);
  const startedAt = useRef(0);
  // Tab indents in the editor; after Escape, Tab moves focus on as usual.
  const tabLeaves = useRef(false);
  const outputRef = useRef(null);

  const preset = PRESETS.find((p) => p.id === presetId);
  const code = codes[presetId];
  const edited = code !== preset.code;

  const append = useCallback((stream, text) => {
    setOutput((prev) => capOutput([...prev, {stream, text}]));
  }, []);

  const handle = useCallback(
    (msg) => {
      if (msg.type === 'status') setStage(msg.stage);
      else if (msg.type === 'out') append(msg.stream, msg.text);
      else if (msg.type === 'done') {
        if (!msg.ok) append('err', msg.text);
        setLastRun({ok: msg.ok, ms: Math.round(performance.now() - startedAt.current)});
        setPhase('idle');
      } else if (msg.type === 'fatal' && currentRuntime()?.info) {
        append('err', msg.text);
        setPhase('idle');
      }
    },
    [append],
  );

  useEffect(() => {
    if (currentRuntime()) currentRuntime().handler = handle;
    return () => {
      if (currentRuntime()?.handler === handle) currentRuntime().handler = null;
    };
  }, [handle]);

  useEffect(() => {
    if (outputRef.current) outputRef.current.scrollTop = outputRef.current.scrollHeight;
  }, [output]);

  const run = useCallback(async () => {
    if (phase !== 'idle') return;
    setOutput([]);
    setLastRun(null);
    setBootFailed(false);
    const runtime = startRuntime(sdkVersion, indexURL);
    runtime.handler = handle;
    if (!runtime.info) {
      setPhase('booting');
      try {
        await runtime.ready;
      } catch (err) {
        stopRuntime();
        append(
          'err',
          `Could not start Python: ${err.message}\nCheck your connection and run again. The playground needs cdn.jsdelivr.net and pypi.org.`,
        );
        setPhase('idle');
        setStage(null);
        setBootFailed(true);
        return;
      }
      setInfo(runtime.info);
      setStage(null);
    }
    setPhase('running');
    startedAt.current = performance.now();
    runtime.worker.postMessage({type: 'run', code});
  }, [phase, sdkVersion, indexURL, handle, append, code]);

  const stop = useCallback(() => {
    stopRuntime();
    setInfo(null);
    setStage(null);
    setPhase('idle');
    setLastRun({stopped: true});
    append('err', 'Stopped. Python starts again on the next run.');
  }, [append]);

  const onKeyDown = (e) => {
    if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') {
      e.preventDefault();
      run();
    } else if (e.key === 'Escape') {
      tabLeaves.current = true;
    } else if (e.key === 'Tab' && !e.shiftKey && !tabLeaves.current) {
      e.preventDefault();
      const el = e.currentTarget;
      const {selectionStart: start, selectionEnd: end} = el;
      const next = `${code.slice(0, start)}    ${code.slice(end)}`;
      setCodes((prev) => ({...prev, [presetId]: next}));
      requestAnimationFrame(() => {
        el.selectionStart = el.selectionEnd = start + 4;
      });
    }
  };

  let statusText;
  if (phase === 'booting') statusText = `${STAGE_TEXT[stage] || 'Starting Python'}…`;
  else if (phase === 'running') statusText = 'Running…';
  else if (bootFailed) statusText = 'Python did not start';
  else if (lastRun && lastRun.stopped) statusText = 'Stopped';
  else if (lastRun) statusText = lastRun.ok ? `Finished in ${lastRun.ms} ms` : `Stopped with an error after ${lastRun.ms} ms`;
  else if (info) statusText = 'Ready';
  else statusText = 'Python starts on the first run';

  return (
    <div className="pg">
      <div className="pg__tabs" role="tablist" aria-label="Examples">
        {PRESETS.map((p) => (
          <button
            key={p.id}
            type="button"
            role="tab"
            aria-selected={p.id === presetId}
            className={`pg__tab ${p.id === presetId ? 'pg__tab--active' : ''}`}
            onClick={() => setPresetId(p.id)}>
            {p.label}
            {codes[p.id] !== p.code ? <span className="pg__tab-edited" title="Edited" aria-label="edited" /> : null}
          </button>
        ))}
      </div>

      <p className="pg__summary">{preset.summary}</p>

      <div className="pg__panes">
        <div className="pg__pane">
          <div className="pg__bar">
            <label htmlFor="pg-code" className="sx-label">
              main.py{edited ? ' · edited' : ''}
            </label>
            <span className="pg__keys" id="pg-keys">
              Ctrl or ⌘ + Enter runs · Esc, then Tab, leaves the editor
            </span>
          </div>
          <textarea
            id="pg-code"
            className="pg__code"
            value={code}
            onChange={(e) => setCodes((prev) => ({...prev, [presetId]: e.target.value}))}
            onKeyDown={onKeyDown}
            onFocus={() => {
              tabLeaves.current = false;
            }}
            aria-describedby="pg-keys"
            spellCheck={false}
            autoCapitalize="off"
            autoComplete="off"
            autoCorrect="off"
            wrap="off"
          />
        </div>

        <div className="pg__pane">
          <div className="pg__bar">
            <span className="sx-label">Output</span>
            <span className={`pg__status pg__status--${phase}`} role="status">
              {phase !== 'idle' ? <span className="pg__spinner" aria-hidden="true" /> : null}
              {statusText}
            </span>
          </div>
          <pre className="pg__out" ref={outputRef} aria-live="polite">
            {output.length ? (
              output.map((line, i) => (
                // eslint-disable-next-line react/no-array-index-key
                <span key={i} className={line.stream === 'err' ? 'pg__err' : undefined}>
                  {line.text}
                  {'\n'}
                </span>
              ))
            ) : (
              <span className="pg__placeholder">
                {phase === 'booting'
                  ? 'The first run downloads about 25 MB. Your browser caches it, so later visits start faster.'
                  : 'Press Run to execute this example.'}
              </span>
            )}
          </pre>
        </div>
      </div>

      <div className="pg__foot">
        <div className="pg__actions">
          {phase === 'idle' ? (
            <button type="button" className="btn btn--primary btn--sm" onClick={run}>
              Run
            </button>
          ) : (
            <button type="button" className="btn btn--primary btn--sm" onClick={stop}>
              Stop
            </button>
          )}
          <button
            type="button"
            className="btn btn--ghost btn--sm"
            disabled={!edited}
            onClick={() => setCodes((prev) => ({...prev, [presetId]: preset.code}))}>
            Restore the example
          </button>
        </div>
        <p className="pg__env">
          {info ? (
            <>
              taco-agent {info.version} · Python {info.python} on Pyodide {PYODIDE_VERSION}
              {!info.pinned
                ? ` · taco-agent ${sdkVersion} could not be installed (${info.pinError}), so this is the latest release`
                : ''}
            </>
          ) : (
            <>
              taco-agent {sdkVersion} · Python on Pyodide {PYODIDE_VERSION} · runs in your browser
            </>
          )}
        </p>
      </div>
    </div>
  );
}
