/**
 * The real taco-agent package in the browser. Python (Pyodide) lives in a Web
 * Worker so the page stays responsive and Stop can end a run that never
 * returns. The worker is kept for the whole visit, so a second run, on this
 * page or another, starts immediately.
 */
import {PYODIDE_VERSION, playgroundRequirements} from '@site/src/data/playground-presets';

const CDN_INDEX_URL = `https://cdn.jsdelivr.net/pyodide/v${PYODIDE_VERSION}/full/`;

export const STAGE_TEXT = {
  download: `Downloading Python (Pyodide ${PYODIDE_VERSION})`,
  install: 'Installing taco-agent and its dependencies from PyPI',
};

// A module worker built from a string, so it needs no bundler support.
// Pyodide 314 and later only run in module workers.
const WORKER_SOURCE = `
let py = null;

function trimTraceback(message) {
  const lines = String(message).split('\\n');
  const start = lines.findIndex((l) => l.includes('File "<exec>"'));
  if (start < 0) return String(message).trim();
  return ['Traceback (most recent call last):', ...lines.slice(start)].join('\\n').trim();
}

async function install(requirements) {
  await py.runPythonAsync('import micropip\\nawait micropip.install(' + JSON.stringify(requirements) + ')');
}

// The line of a Python error that names the exception, without the traceback.
function errorSummary(err) {
  const lines = String((err && err.message) || err).split('\\n').map((l) => l.trim()).filter(Boolean);
  const named = lines.filter((l) => /^[A-Za-z_][\\w.]*(Error|Exception)\\b/.test(l));
  const line = named.length ? named[named.length - 1] : lines[lines.length - 1] || 'unknown error';
  return line.length > 300 ? line.slice(0, 300) + '…' : line;
}

async function boot({indexURL, requirements, fallback}) {
  postMessage({type: 'status', stage: 'download'});
  const {loadPyodide} = await import(indexURL + 'pyodide.mjs');
  py = await loadPyodide({indexURL});
  py.setStdout({batched: (text) => postMessage({type: 'out', stream: 'out', text})});
  py.setStderr({batched: (text) => postMessage({type: 'out', stream: 'err', text})});
  postMessage({type: 'status', stage: 'install'});
  await py.loadPackage('micropip', {messageCallback() {}});
  let pinError = null;
  try {
    await install(requirements);
  } catch (err) {
    // Usually the release this site was built from is not on PyPI yet, but
    // say what actually failed, then try the latest release.
    pinError = errorSummary(err);
    postMessage({
      type: 'out',
      stream: 'err',
      text: 'Could not install ' + requirements[requirements.length - 1] + ': ' + pinError + '\\nTrying the latest release instead.',
    });
    try {
      await install(fallback);
    } catch (err2) {
      throw new Error('Installing taco-agent failed: ' + errorSummary(err2));
    }
  }
  const version = py.runPython("from importlib.metadata import version\\nversion('taco-agent')");
  const python = py.runPython("import sys\\n'.'.join(map(str, sys.version_info[:3]))");
  postMessage({type: 'ready', version, python, pinned: pinError === null, pinError});
}

async function run({code, id}) {
  const ns = py.runPython("dict(__name__='__main__')");
  try {
    await py.runPythonAsync(code, {globals: ns});
    postMessage({type: 'done', id, ok: true});
  } catch (err) {
    const exit = err.type === 'SystemExit';
    const text = exit
      ? String(err.message).trim().split('\\n').pop().replace(/^SystemExit:\\s*/, '')
      : trimTraceback(err.message || err);
    postMessage({type: 'done', id, ok: false, text});
  } finally {
    ns.destroy();
  }
}

onmessage = (event) => {
  const msg = event.data;
  const job = msg.type === 'boot' ? boot(msg) : run(msg);
  job.catch((err) => postMessage({type: 'fatal', text: String((err && err.message) || err)}));
};
`;

let runtime = null;

/** The Python that is already running, if any. */
export const currentRuntime = () => runtime;

/** Starts Python, or returns the one that is running. ``ready`` settles once taco-agent is installed. */
export function startRuntime(sdkVersion, indexURL) {
  if (runtime) return runtime;
  const blobUrl = URL.createObjectURL(new Blob([WORKER_SOURCE], {type: 'text/javascript'}));
  const worker = new Worker(blobUrl, {type: 'module'});
  const rt = {worker, info: null, handler: null};
  rt.ready = new Promise((resolve, reject) => {
    worker.onmessage = (event) => {
      const msg = event.data;
      if (msg.type === 'ready') {
        rt.info = msg;
        URL.revokeObjectURL(blobUrl);
        resolve(rt);
      } else if (msg.type === 'fatal' && !rt.info) {
        reject(new Error(msg.text));
      }
      if (rt.handler) rt.handler(msg);
    };
    worker.onerror = (event) => {
      event.preventDefault();
      reject(new Error(event.message || 'The Python worker could not start.'));
    };
  });
  worker.postMessage({
    type: 'boot',
    indexURL: indexURL || CDN_INDEX_URL,
    requirements: playgroundRequirements(sdkVersion),
    fallback: playgroundRequirements(null),
  });
  runtime = rt;
  return rt;
}

export function stopRuntime() {
  if (runtime) runtime.worker.terminate();
  runtime = null;
}
