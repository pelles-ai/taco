"""The page of ``taco map`` and of saved jobs. Text from agents is never read as HTML.

A saved page has its jobs in it (see ``_saved_job.py``) and shows them with a
player. Without them, the page asks ``taco map`` for what is happening now.
"""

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
  .alone main { grid-template-columns: minmax(0, 1fr); } .alone nav { display: none; }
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
  .act { border: 1px solid var(--line); border-radius: 6px; padding: .35rem .8rem; }
  .act:hover { background: var(--panel); }
  .act.main { background: var(--lamp); border-color: var(--lamp); color: #1c1408; font-weight: 600; min-width: 5rem; text-align: center; }
  .player { display: flex; flex-wrap: wrap; align-items: center; gap: .6rem; margin: 0 0 1.6rem; }
  .player input { flex: 1 1 14rem; min-width: 8rem; accent-color: var(--lamp); height: 1.6rem; }
  .player output { min-width: 9.5rem; color: var(--soft); font-variant-numeric: tabular-nums; }
  .head { border-left: 2px solid var(--lamp); z-index: 1; pointer-events: none; }
  .story { list-style: none; padding: .3rem 0; margin-top: .8rem; max-height: 24rem; overflow: auto; border: 1px solid var(--line); border-radius: 8px; max-width: 46rem; position: relative; }
  .story button { display: grid; grid-template-columns: 5rem minmax(0, 1fr); gap: 1rem; width: 100%; padding: .28rem 1rem; overflow-wrap: anywhere; }
  .story button:hover, .story [aria-current=true] { background: var(--panel); }
  .story [aria-current=true] { box-shadow: inset 3px 0 var(--lamp); }
  .story .ahead { color: var(--off); }
  .story span { color: var(--soft); font-variant-numeric: tabular-nums; text-align: right; }
  h2.part { font-size: 1.1rem; font-weight: 600; margin: 2.2rem 0 .3rem; }
  .against { display: flex; flex-wrap: wrap; align-items: center; gap: .6rem; margin-bottom: 1.6rem; }
  select { font: inherit; color: var(--text); background: var(--panel); border: 1px solid var(--line); border-radius: 6px; padding: .35rem .5rem; max-width: 100%; }
  table { border-collapse: collapse; margin: 0 0 1.6rem; max-width: 60rem; width: 100%; }
  th, td { text-align: left; vertical-align: top; padding: .45rem 1rem .45rem 0; border-top: 1px solid var(--line); font-weight: 400; overflow-wrap: anywhere; }
  thead td { border: 0; } thead th { border: 0; font-weight: 600; } tbody th { color: var(--soft); width: 11rem; }
  td.same { color: var(--soft); }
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
    <div id="watched">
      <h2 id="agents-title">Agents you watch</h2>
      <ul id="agents" aria-labelledby="agents-title"></ul>
    </div>
  </nav>
  <section><div id="top"></div><div id="tools"></div><div id="view"></div><div id="more"></div></section>
</main>
<!--SAVED-->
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

const saved = $('saved') && JSON.parse($('saved').textContent);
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

/** The picture of a job. A replay also gives how long all of it takes, and has bars that are not there yet. */
function picture(job, now, length = (job.end ?? now) - job.start, redraw = () => draw(true)) {
  const span = Math.max(length, 0.05) * 1.02, head = length && now < job.start + length && job.end === null && saved;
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
    const limits = new Set(row.bars.filter((b) => b && (b.end === null || b.state === 'late') && b.deadline && b.deadline < job.start + span).map((b) => b.deadline));
    for (const at of limits) track.append(el('i', {class: 'mark limit', title: 'Deadline', style: {left: x(at)}}));
    if (head) track.append(el('i', {class: 'mark head', style: {left: x(now)}}));
    row.bars.forEach((bar, b) => {
      if (!bar) return;
      const key = `${job.id}/${r}/${b}`, [text, kind] = look(bar), on = picked === key;
      const last = bar.end ?? (job.end ?? now);
      track.append(el('button', {
        class: `bar ${kind}`, 'data-key': key, 'aria-pressed': on, title: text,
        'aria-label': `${row.agent}${bar.round ? `, round ${bar.round}` : ''}: ${text}, ${took(last - bar.start)}`,
        style: {left: x(bar.start), width: `calc(${x(last)} - ${x(bar.start)})`},
        onclick: () => { picked = on ? null : key; redraw(); },
      }));
      if (on) detail = about(row, bar, last);
    });
    const newest = row.bars.findLast((bar) => bar), [text, kind] = newest ? look(newest) : ['Not asked yet', 'off'];
    const trade = row.trade && row.trade !== 'general' && !row.agent.toLowerCase().includes(row.trade.toLowerCase()) ? row.trade : null;
    grid.append(el('div', {class: 'row'},
      el('div', {class: 'name', title: row.agent, style: {paddingLeft: `${row.depth * 1.3}rem`}}, row.agent,
        trade ? el('small', {}, ` ${trade}`) : null),
      track,
      el('div', {class: `now t-${kind}`}, text, newest ? el('small', {}, ` ${took((newest.end ?? job.end ?? now) - newest.start)}`) : null)));
  });
  return [grid, detail];
}

function about(row, bar, last) {
  const facts = [
    ['Asked for', bar.taskType], ['Round', bar.round], ['Asked at', clock(bar.start)],
    [bar.end === null ? 'So far' : 'Took', took(last - bar.start)],
    ['Deadline', bar.deadline ? clock(bar.deadline) + (bar.movedFrom ? `, moved from ${clock(bar.movedFrom)}` : '') : 'none'],
    ['More time', bar.notTold ? `it does not know: ${bar.notTold}` : null],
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
  if (pressed && !now) return;
  const same = JSON.stringify([data.jobs, data.agents, chosen]);
  const live = data.jobs.some((j) => j.end === null);
  if (!now && !live && same === drawn) return;
  drawn = same;
  const job = data.jobs.find((j) => j.id === chosen) || data.jobs[0];
  listJobs(data.jobs, job, (j) => `${clock(j.start)}, ${outcome(j)}`, () => draw(true));
  fill($('agents'), ...data.agents.map((a) => el('li', {class: 'agent'}, a.name || a.url,
    el('span', {class: a.problem ? 'problem' : null}, a.problem || a.url))));
  if (!job) return fill($('view'), nothing());
  const [grid, detail] = picture(job, data.now);
  fill($('top'), el('h1', {}, job.headline), facts(job, (job.end ?? data.now) - job.start));
  fill($('tools'), el('div', {class: 'player'}, el('button', {class: 'act', 'data-key': 'save', onclick: () => keep(job.id)}, 'Save this job')));
  fill($('view'), grid, neverFound(job), detail);
}

const outcome = (j) => j.end === null ? 'running' : j.how === 'canceled' ? 'canceled' : j.complete === false ? 'not complete' : 'done';
const facts = (job, length) => el('p', {class: 'facts'}, [job.by, job.rounds.length ? count(job.rounds.length, 'round') : null, count(job.asked, 'question'), took(length)].filter(Boolean).join(', '));
const neverFound = (job) => job.missing.length ? el('p', {class: 'note'}, `Never found, so never asked: ${job.missing.join(', ')}`) : null;

function listJobs(jobs, current, about, redraw) {
  fill($('jobs'), ...jobs.map((j) => el('li', {}, el('button', {
    class: 'job', 'data-key': j.id, 'aria-current': j === current,
    onclick: () => { chosen = j.id; picked = null; redraw(); },
  }, j.by, el('span', {}, about(j))))));
}

/** Downloads a job as a page that replays it. */
async function keep(id) {
  try {
    const reply = await fetch(`api/saved?job=${encodeURIComponent(id)}`, {headers: {Authorization: `Bearer ${sessionStorage.getItem('tacoMap')}`}});
    if (!reply.ok) throw new Error(reply.status);
    const {name, page} = await reply.json(), url = URL.createObjectURL(new Blob([page], {type: 'text/html'}));
    el('a', {href: url, download: name}).click();
    setTimeout(() => URL.revokeObjectURL(url), 60000);
  } catch {
    $('tools').append(el('p', {class: 'note'}, 'This job could not be saved.'));
  }
}

// ---- Saved jobs -------------------------------------------------------------

const ALSO = {'working': 'went on working', 'waiting-for-approval': 'waits for a person to approve', 'asked-a-question': 'asked a question',
  'stopping': 'was told to stop', 'answered': 'answered', 'late': 'was late', 'failed': 'failed', 'rejected': 'refused',
  'not-approved': 'was not approved', 'could-not-stop': 'could not be stopped', 'out-of-date': 'gave an answer that is out of date',
  'not-needed': 'was no longer needed', 'withdrawn': 'was no longer needed', 'canceled': 'stopped, because the job was canceled'};

/** The job as it was at one moment. Bars that were not there yet are null. */
function moment(one, at) {
  const over = at >= one.until;
  const then = (list = []) => list.findLast(([when]) => over || when <= at)?.[1];
  const rows = one.job.rows.map((row) => ({...row, bars: row.bars.map((bar) => {
    const was = then(one.history[bar.id]);
    return was ? {...bar, ...was} : null;
  })}));
  return {...one.job, ...then(one.says), rows, asked: rows.flatMap((r) => r.bars.filter(Boolean)).length,
    rounds: one.job.rounds.filter((r) => over || r.at <= at), missing: over ? one.job.missing : []};
}

/** Every step in words, oldest first. */
function story(one) {
  const steps = [], above = [];
  for (const row of one.job.rows) {
    above[row.depth] = row.agent;
    const by = row.depth ? above[row.depth - 1] : one.job.by;
    for (const bar of row.bars) {
      let before = null;
      for (const [at, now] of one.history[bar.id] || []) {
        if (!before) steps.push([bar.start, `${by} asked ${row.agent}${one.job.rounds.length > 1 && !row.depth ? ` (round ${bar.round})` : ''}`]);
        if (before ? now.state !== before.state : now.state !== 'working') steps.push([at, `${row.agent} ${ALSO[now.state] || now.state}${now.reason ? `: ${now.reason}` : ''}`]);
        else if (before && now.stop && !before.stop && now.stop.outcome !== 'could-not-stop') steps.push([at, `${row.agent} ${now.stop.outcome === 'stopped' ? 'stopped working' : 'had already finished'}`]);
        if (before && now.deadline > before.deadline) steps.push([at, `${by} gave ${row.agent} ${took(now.deadline - before.deadline)} more`]);
        if (before && now.notTold && !before.notTold) steps.push([at, `${row.agent} does not know that it has more time: ${now.notTold}`]);
        before = now;
      }
    }
  }
  const [at, end] = one.says[one.says.length - 1];
  steps.push(one.job.end === null ? [one.until, 'Saved here, while it was still running'] : [one.job.end, end.headline]);
  return steps.sort((a, b) => a[0] - b[0]);
}

const day = (at) => new Date(at * 1000).toLocaleDateString([], {day: 'numeric', month: 'short', year: 'numeric'});
const lengthOf = (one) => one.until - one.job.start;
const named = (one) => `${one.job.by}, ${day(one.job.start)} ${clock(one.job.start)}`;

function replay({jobs, savedBy}) {
  let one, other = null, steps, gone, playing = null;
  document.body.classList.toggle('alone', jobs.length === 1);
  $('watched').remove();

  const length = () => Math.max(lengthOf(one), other ? lengthOf(other) : 0, 0.001);
  const play = el('button', {class: 'act main', onclick: () => playing ? stop() : start()}, 'Play');
  const slider = el('input', {type: 'range', min: 0, max: 1000, step: 1, 'aria-label': 'Time in the job', oninput: () => go(slider.value / 1000 * length())});
  const time = el('output');
  const jump = (way) => {
    const now = gone + way * 1e-6, all = steps.map(([at]) => at - one.job.start);
    go((way > 0 ? all.find((at) => at > now + 1e-4) : all.findLast((at) => at < now - 1e-4)) ?? (way > 0 ? length() : 0));
  };
  const player = el('div', {class: 'player'}, play, el('button', {class: 'act', onclick: () => jump(-1)}, 'Step back'),
    el('button', {class: 'act', onclick: () => jump(1)}, 'Step on'), slider, time);
  const list = el('ol', {class: 'story'});
  const select = el('select', {'aria-label': 'Compare with', onchange: () => { other = jobs.find((j) => j.job.id === select.value) || null; picked = null; go(length()); }});
  const against = el('div', {class: 'against'}, 'Compare with', select);

  function choose() {
    one = jobs.find((j) => j.job.id === chosen) || jobs[0];
    if (other === one) other = null;
    steps = story(one);
    list.replaceChildren(...steps.map(([at, text]) => el('li', {}, el('button', {onclick: () => go(at - one.job.start)}, el('span', {}, at - one.job.start < 0.001 ? 'Start' : took(at - one.job.start)), text))));
    select.replaceChildren(el('option', {value: ''}, 'nothing'), ...jobs.filter((j) => j !== one).map((j) => el('option', {value: j.job.id}, `${named(j)}, ${outcome(j.job)}`)));
    select.value = other ? other.job.id : '';
    $('more').replaceChildren(el('h2', {class: 'part'}, 'What happened'), list,
      el('p', {class: 'note'}, `Saved ${day(one.savedAt)} ${clock(one.savedAt)}, on a page made by ${savedBy}. It shows who did what and when, not the requests or the answers.`));
    $('tools').replaceChildren(player, ...(jobs.length > 1 ? [against] : []));
    go(length());
  }

  function go(to) {
    stop();
    show(to);
  }

  function show(to, playingOn = false) {
    gone = Math.min(Math.max(to, 0), length());
    slider.value = gone / length() * 1000;
    time.textContent = `${took(gone)} of ${took(length())}`;
    slider.setAttribute('aria-valuetext', time.textContent);
    if (playingOn && pressed) return;
    const over = gone >= length(), redraw = () => show(gone);
    // At the end, everything counts, also what was only learned after it.
    const at = (j) => over ? Math.max(j.until, j.job.start + gone) : j.job.start + gone;
    const now = moment(one, at(one)), [grid, detail] = picture(now, Math.min(at(one), one.until), length(), redraw);
    listJobs(jobs.map((j) => j.job), one.job, (j) => `${day(j.start)} ${clock(j.start)}, ${outcome(j) === 'running' ? 'still running when saved' : outcome(j)}`, choose);
    fill($('top'), el('h1', {}, now.headline), facts(now, Math.min(gone, lengthOf(one))));
    let second = [];
    if (other) {
      const [grid2, detail2] = picture(moment(other, at(other)), Math.min(at(other), other.until), length(), redraw);
      second = [el('h2', {class: 'part'}, named(other)), grid2, detail2];
    }
    fill($('view'), other ? compare(one, other) : null, other ? el('h2', {class: 'part'}, named(one)) : null, grid, neverFound(now), detail, ...second);
    $('more').firstChild.textContent = other ? `What happened in ${named(one)}` : 'What happened';
    let current = -1;
    steps.forEach(([when], i) => { if (over || when - one.job.start <= gone + 1e-4) current = i; });
    [...list.children].forEach((item, i) => {
      item.firstChild.setAttribute('aria-current', i === current);
      item.firstChild.classList.toggle('ahead', i > current);
    });
    const here = list.children[Math.max(current, 0)];
    if (here && (here.offsetTop < list.scrollTop || here.offsetTop + here.offsetHeight > list.scrollTop + list.clientHeight)) list.scrollTop = here.offsetTop - list.clientHeight / 2;
  }

  /** Long waits are cut short: every step gets time, but no wait gets much. */
  function start() {
    const all = [one, other].filter(Boolean).flatMap((j) => story(j).map(([at]) => at - j.job.start));
    const stops = [0, ...all.map((at) => Math.min(Math.max(at, 0), length())), length()].sort((a, b) => a - b);
    const pace = Math.min(15, Math.max(5, length()));  // seconds to play all of it
    const waits = stops.slice(1).map((at, i) => at - stops[i] < 1e-4 ? 0 : Math.min(1.6, Math.max(0.25, (at - stops[i]) / length() * pace)));
    const fast = Math.max(1, waits.reduce((a, b) => a + b, 0) / pace);
    let i = 0, within = 0, last = null;
    if (gone < length()) {
      i = Math.max(0, stops.findLastIndex((at) => at <= gone));
      within = Math.min(1, (gone - stops[i]) / Math.max(stops[i + 1] - stops[i], 1e-9));
    }
    play.textContent = 'Pause';
    const frame = (t) => {
      if (last === null || t - last > 40) {
        let left = last === null ? 0 : Math.min(t - last, 1000) / 1000 * fast;
        last = t;
        while (i < waits.length && left >= waits[i] * (1 - within)) { left -= waits[i] * (1 - within); i += 1; within = 0; }
        if (i >= waits.length) return go(length());
        within += left / waits[i];
        show(stops[i] + (stops[i + 1] - stops[i]) * within, true);
      }
      playing = requestAnimationFrame(frame);
    };
    playing = requestAnimationFrame(frame);
  }
  function stop() {
    if (playing) cancelAnimationFrame(playing);
    playing = null;
    play.textContent = 'Play';
  }
  choose();
}

/** What two jobs have in common and what not. */
function compare(a, b) {
  const drawings = (one) => {
    const all = {};
    for (const row of one.job.rows) for (const bar of row.bars) for (const [k, v] of Object.entries(bar.basis)) (all[k] ||= new Set()).add(v);
    return Object.entries(all).map(([k, v]) => `${k} revision ${[...v].join(', then ')}`).join('; ') || 'not given';
  };
  const last = (one, agent) => {
    const row = one.job.rows.find((r) => r.agent === agent);
    if (!row) return 'Not asked';
    const bar = row.bars[row.bars.length - 1];
    return `${look(bar)[0]} after ${took((bar.end ?? one.until) - bar.start)}${row.bars.length > 1 ? `, asked ${row.bars.length} times` : ''}`;
  };
  const agents = [...new Set([...a.job.rows, ...b.job.rows].map((r) => r.agent))];
  const lines = [
    ['Result', a.job.headline, b.job.headline], ['Took', took(lengthOf(a)), took(lengthOf(b))],
    ['Rounds', a.job.rounds.length || 1, b.job.rounds.length || 1], ['Questions', a.job.asked, b.job.asked],
    ['Drawings', drawings(a), drawings(b)], ...agents.map((agent) => [agent, last(a, agent), last(b, agent)]),
  ];
  return el('table', {}, el('thead', {}, el('tr', {}, el('td'), el('th', {scope: 'col'}, named(a)), el('th', {scope: 'col'}, named(b)))),
    el('tbody', {}, ...lines.map(([what, x, y]) => el('tr', {}, el('th', {scope: 'row'}, what),
      ...[x, y].map((v) => el('td', {class: String(x) === String(y) ? 'same' : null}, String(v)))))));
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
if (saved) replay(saved); else read();
</script>
</body>
</html>"""
