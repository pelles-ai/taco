"""The page of ``taco map``. Every text from an agent goes in as text, never as HTML."""

HTML_MAP = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Job map</title>
<style>
  :root {
    color-scheme: dark;
    --night: #0c1119; --panel: #141b27; --line: #263042;
    --text: #ece9e3; --soft: #a5adbb;
    --lamp: #f5c078; --done: #6fa3c7; --bad: #ef8573; --off: #7b8596;
  }
  * { box-sizing: border-box; margin: 0; }
  body { background: var(--night); color: var(--text); font: 15px/1.45 system-ui, sans-serif; min-height: 100vh; }
  button { font: inherit; color: inherit; background: none; border: 0; cursor: pointer; text-align: left; }
  :focus-visible { outline: 2px solid var(--lamp); outline-offset: 2px; }
  main { display: grid; grid-template-columns: 17rem minmax(0, 1fr); min-height: 100vh; }
  nav { border-right: 1px solid var(--line); padding: 1.5rem 1rem; }
  nav h2 { font-size: 1rem; font-weight: 600; margin: 0 .6rem .5rem; }
  nav ul { list-style: none; padding: 0; margin: 0 0 2rem; }
  .job { display: block; width: 100%; padding: .55rem .6rem; border-radius: 6px; }
  .job:hover { background: var(--panel); }
  .job[aria-current=true] { background: var(--panel); box-shadow: inset 3px 0 var(--lamp); }
  .job span, .agent span { display: block; color: var(--soft); font-size: .87rem; }
  .agent { padding: .35rem .6rem; overflow-wrap: anywhere; }
  .agent .problem { color: var(--bad); }
  section { padding: 2rem 2.5rem 3rem; min-width: 0; }
  h1 { font-size: 1.9rem; font-weight: 500; line-height: 1.2; letter-spacing: -.01em; max-width: 34ch; text-wrap: balance; }
  .facts { color: var(--soft); margin: .6rem 0 2rem; }
  .note { max-width: 62ch; color: var(--soft); margin-top: .8rem; }
  .row { display: grid; grid-template: 'name track now' / 15rem minmax(0, 1fr) 13rem; column-gap: 1rem; border-top: 1px solid var(--line); }
  .row.top { border: 0; }
  .name { grid-area: name; padding: .5rem 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .name small, .now small { color: var(--soft); font-size: .84rem; }
  .now { grid-area: now; padding: .5rem 0; font-size: .92rem; }
  .track { grid-area: track; position: relative; min-height: 2.5rem; }
  .ruler { min-height: 1.7rem; color: var(--soft); font-size: .84rem; }
  .ruler span { position: absolute; bottom: .3rem; padding-left: .35rem; white-space: nowrap; }
  .mark { position: absolute; top: 0; bottom: 0; border-left: 1px solid var(--line); }
  .limit { border-left: 2px dashed var(--bad); }
  .bar { position: absolute; top: .62rem; height: 1.25rem; min-width: 5px; border-radius: 3px; background: var(--done); }
  .bar[aria-pressed=true] { box-shadow: 0 0 0 2px var(--night), 0 0 0 4px var(--text); }
  .bar.lamp { background: linear-gradient(90deg, #b98242, var(--lamp)); }
  .bar.person { background: repeating-linear-gradient(135deg, var(--lamp) 0 6px, #8a6233 6px 12px); }
  .bar.old { background: none; border: 2px solid var(--done); opacity: .65; }
  .bar.bad { background: var(--bad); }
  .bar.off { background: none; border: 2px dashed var(--off); }
  .t-lamp, .t-person { color: var(--lamp); } .t-bad { color: var(--bad); } .t-off, .t-old { color: var(--soft); }
  .detail { margin-top: 2rem; background: var(--panel); border-radius: 8px; padding: 1.1rem 1.3rem; max-width: 46rem; }
  .detail h3 { font-size: 1.05rem; font-weight: 600; margin-bottom: .5rem; }
  .detail dl { display: grid; grid-template-columns: 9rem minmax(0, 1fr); gap: .25rem 1rem; }
  .detail dt { color: var(--soft); } .detail dd { margin: 0; overflow-wrap: anywhere; }
  .empty { max-width: 60ch; } .empty p { color: var(--soft); margin-top: .8rem; }
  code { font-family: ui-monospace, Menlo, Consolas, monospace; font-size: .92em; color: var(--text); }
  @media (max-width: 1000px) { .row { grid-template-columns: 11rem minmax(0, 1fr) 11rem; } }
  @media (max-width: 860px) {
    main { display: block; } nav { border: 0; border-bottom: 1px solid var(--line); padding: 1rem .6rem; } nav ul { margin-bottom: 1rem; }
    section { padding: 1.4rem 1.1rem 2rem; } h1 { font-size: 1.5rem; }
    .row { grid-template: 'name now' 'track track' / minmax(0, 1fr) auto; }
  }
</style>
</head>
<body>
<main>
  <nav aria-label="Jobs and agents">
    <h2 id="jobs-title">Jobs</h2>
    <ul id="jobs" aria-labelledby="jobs-title"></ul>
    <h2 id="agents-title">Agents you watch</h2>
    <ul id="agents" aria-labelledby="agents-title"></ul>
  </nav>
  <section id="view"></section>
</main>
<script>
const LOOKS = {
  'working': ['Working', 'lamp'], 'waiting-for-approval': ['Waiting for a person', 'person'],
  'asked-a-question': ['Asked a question', 'person'], 'stopping': ['Being stopped', 'off'],
  'answered': ['Answered', 'done'], 'late': ['Late', 'bad'], 'failed': ['Failed', 'bad'],
  'rejected': ['Refused', 'bad'], 'not-approved': ['Not approved', 'bad'],
  'could-not-stop': ['Could not be stopped', 'bad'], 'out-of-date': ['Out of date', 'old'],
  'not-needed': ['Not needed', 'off'], 'withdrawn': ['No longer needed', 'off'],
  'canceled': ['Canceled', 'off'],
};
const look = (bar) => bar.askedAgain ? ['Asked again later', 'old'] : LOOKS[bar.state] || [bar.state, 'off'];
const $ = (id) => document.getElementById(id);

/** An element. Children are text or elements, so nothing an agent sends is read as HTML. */
function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === 'style') Object.assign(node.style, v);
    else if (k.startsWith('on')) node[k] = v;
    else if (v !== null && v !== undefined) node.setAttribute(k, v);
  }
  node.append(...children.filter((c) => c !== null && c !== undefined));
  return node;
}
const clock = (at) => new Date(at * 1000).toLocaleTimeString([], {hour12: false});
const took = (s) => s < 1 ? `${Math.round(s * 1000)} ms` : s < 10 ? `${s.toFixed(1)} s` : s < 90 ? `${Math.round(s)} s` : `${Math.round(s / 60)} min`;
const count = (n, one) => `${n} ${one}${n === 1 ? '' : 's'}`;

let chosen = null, picked = null, data = null, drawn = '', pressed = false;
// A click needs the same button at its start and its end, so nothing is redrawn in between.
addEventListener('pointerdown', () => { pressed = true; });
for (const end of ['pointerup', 'pointercancel', 'blur']) addEventListener(end, () => setTimeout(() => { pressed = false; }));

/** Redraws one part and keeps the keyboard where it was. */
function fill(node, ...children) {
  const key = node.contains(document.activeElement) ? document.activeElement.dataset.key : null;
  node.replaceChildren(...children.filter(Boolean));
  if (key) [...node.querySelectorAll('[data-key]')].find((n) => n.dataset.key === key)?.focus({preventScroll: true});
}

function step(span) {
  const rough = span / 5, ten = 10 ** Math.floor(Math.log10(rough));
  return [1, 2, 5, 10].map((n) => n * ten).find((n) => n >= rough);
}

/** A round's name where there is room for it, else its number, else nothing. Room is in percent. */
function roundLabels(rounds, place) {
  let free = 0;
  return rounds.flatMap((r, i) => {
    const at = place(r.at), room = (rounds[i + 1] ? place(rounds[i + 1].at) : 100) - at;
    if (at < free) return [];
    free = at + (room >= 17 ? 17 : 5);
    return [[r, room >= 17 ? `Round ${r.round}` : `${r.round}`]];
  });
}

function picture(job, now) {
  const end = job.end ?? now, span = Math.max(end - job.start, 0.05) * 1.02;
  const x = (at) => `${Math.min(100, Math.max(0, (at - job.start) / span * 100))}%`;
  const marks = () => job.rounds.map((r) => el('i', {class: 'mark', style: {left: x(r.at)}}));
  const grid = el('div');
  const many = job.rounds.length > 1;
  const labels = many
    ? roundLabels(job.rounds, (at) => (at - job.start) / span * 100).map(([r, text]) => el('span', {title: `Round ${r.round}`, style: {left: x(r.at)}}, text))
    : Array.from({length: Math.floor(span / step(span)) + 1}, (_, i) => i * step(span))
        .map((s) => el('span', {style: {left: x(job.start + s)}}, s ? took(s) : 'Start'));
  grid.append(el('div', {class: 'row top'}, el('div', {class: 'track ruler'}, ...labels)));
  let detail = null;
  job.rows.forEach((row, r) => {
    const track = el('div', {class: 'track'}, ...marks());
    const limits = new Set(row.bars.filter((b) => (b.end === null || b.state === 'late') && b.deadline && b.deadline < job.start + span).map((b) => b.deadline));
    for (const at of limits) track.append(el('i', {class: 'mark limit', title: 'Deadline', style: {left: x(at)}}));
    row.bars.forEach((bar, b) => {
      const key = `${job.id}/${r}/${b}`, [text, kind] = look(bar), on = picked === key;
      const last = bar.end ?? (job.end ?? now);
      track.append(el('button', {
        class: `bar ${kind}`, 'data-key': key, 'aria-pressed': on, title: text,
        'aria-label': `${row.agent}${bar.round ? `, round ${bar.round}` : ''}: ${text}, ${took(last - bar.start)}`,
        style: {left: x(bar.start), width: `calc(${x(last)} - ${x(bar.start)})`},
        onclick: () => { picked = on ? null : key; draw(true); },
      }));
      if (on) detail = about(row, bar, last);
    });
    const newest = row.bars[row.bars.length - 1], [text, kind] = look(newest);
    const trade = row.trade && row.trade !== 'general' && !row.agent.toLowerCase().includes(row.trade.toLowerCase()) ? row.trade : null;
    grid.append(el('div', {class: 'row'},
      el('div', {class: 'name', title: row.agent, style: {paddingLeft: `${row.depth * 1.3}rem`}}, row.agent,
        trade ? el('small', {}, ` ${trade}`) : null),
      track,
      el('div', {class: `now t-${kind}`}, text, el('small', {}, ` ${took((newest.end ?? job.end ?? now) - newest.start)}`))));
  });
  return [grid, detail];
}

function about(row, bar, last) {
  const facts = [
    ['Asked for', bar.taskType], ['Round', bar.round], ['Asked at', clock(bar.start)],
    [bar.end === null ? 'So far' : 'Took', took(last - bar.start)],
    ['Deadline', bar.deadline ? clock(bar.deadline) : 'none'],
    ['Drawings', Object.entries(bar.basis).map(([k, v]) => `${k} revision ${v}`).join(', ') || null],
    ['Acts', bar.hop === 'delegated' ? 'on the caller’s behalf' : 'in its own name'],
    ['Reason', bar.reason],
    ['Cancel', bar.stop ? {'stopped': 'it stopped', 'already-finished': 'it had already finished', 'could-not-stop': 'it could not be stopped'}[bar.stop.outcome] + (bar.stop.detail ? ` (${bar.stop.detail})` : '') : null],
    ['Below it', bar.stop?.outcome === 'stopped' && bar.stop.all_stopped !== true ? (bar.stop.all_stopped === false ? 'something may still be working' : 'it did not say whether everything stopped') : null],
    ['Not visible', row.watched ? null : 'whom it asked, because you do not watch this agent'],
  ];
  return el('div', {class: 'detail'}, el('h3', {}, `${row.agent}: ${look(bar)[0].toLowerCase()}`),
    el('dl', {}, ...facts.filter(([, v]) => v !== null && v !== undefined).flatMap(([k, v]) => [el('dt', {}, k), el('dd', {}, String(v))])));
}

function nothing() {
  const ok = data.agents.some((a) => !a.problem);
  return el('div', {class: 'empty'}, el('h1', {}, ok ? 'No shared job yet.' : 'None of your agents can be read yet.'),
    el('p', {}, ok ? 'Start one with fan_out() or coordinate(). It shows up here by itself.' : 'The list on this page says what is missing for each one.'));
}

function draw(now) {
  if (!data || (pressed && !now)) return;
  const same = JSON.stringify([data.jobs, data.agents, chosen]);
  const live = data.jobs.some((j) => j.end === null);
  if (!now && !live && same === drawn) return;
  drawn = same;
  const job = data.jobs.find((j) => j.id === chosen) || data.jobs[0];
  fill($('jobs'), ...data.jobs.map((j) => el('li', {}, el('button', {
    class: 'job', 'data-key': j.id, 'aria-current': j === job,
    onclick: () => { chosen = j.id; picked = null; draw(true); },
  }, j.by, el('span', {}, `${clock(j.start)}, ${j.end === null ? 'running' : j.how === 'canceled' ? 'canceled' : j.complete === false ? 'not complete' : 'done'}`)))));
  fill($('agents'), ...data.agents.map((a) => el('li', {class: 'agent'}, a.name || a.url,
    el('span', {class: a.problem ? 'problem' : null}, a.problem || a.url))));
  if (!job) return fill($('view'), nothing());
  const [grid, detail] = picture(job, data.now);
  fill($('view'),
    el('h1', {}, job.headline),
    el('p', {class: 'facts'}, [job.by, job.rounds.length ? count(job.rounds.length, 'round') : null, count(job.asked, 'question'), took((job.end ?? data.now) - job.start)].filter(Boolean).join(', ')),
    grid,
    job.missing.length ? el('p', {class: 'note'}, `Never found, so never asked: ${job.missing.join(', ')}`) : null,
    detail);
}

// The address `taco map` printed ends in a secret. It stays in this tab.
if (location.hash.length > 1) {
  sessionStorage.setItem('tacoMap', location.hash.slice(1));
  history.replaceState(null, '', location.pathname);
}
const problem = (text) => {
  $('agents').replaceChildren(el('li', {class: 'agent'}, el('span', {class: 'problem'}, text)));
  drawn = '';
};

async function read() {
  try {
    const reply = await fetch('api/map', {headers: {Authorization: `Bearer ${sessionStorage.getItem('tacoMap')}`}});
    if (reply.ok) { data = await reply.json(); draw(false); }
    else if (reply.status === 401) problem('Open the full address that taco map printed.');
  } catch {
    problem('taco map has stopped. This is the last it saw.');
  }
  setTimeout(read, document.hidden ? 2000 : 400);
}
read();
</script>
</body>
</html>"""
