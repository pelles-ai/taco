import Link from '@docusaurus/Link';
import {usePluginData} from '@docusaurus/useGlobalData';

/**
 * How the six schemas feed each other, drawn from the task-type table in
 * spec/task-types.md: an arrow runs from each input schema to the output
 * schema of the task type that consumes it. Node positions are laid out by
 * hand for the current schemas; a schema added later falls into a spare
 * slot on the right until it is given a place.
 */

const NODE_H = 58;

const WIDE = {
  className: 'sgraph__svg--wide',
  size: [916, 380],
  node: 158,
  source: {text: [12, 184], path: 'M 96 190 L 122 190'},
  at: {
    'bom-v1': [207, 190],
    'rfi-v1': [440, 60],
    'estimate-v1': [440, 190],
    'quote-v1': [440, 320],
    'schedule-v1': [645, 100],
    'change-order-v1': [825, 255],
  },
  // Edges that skip a column run through the gap between rows, not behind the boxes.
  routes: {
    'bom-v1>schedule-v1': 'M 286 190 C 334 190, 314 125, 384 125 L 526 125 C 546 125, 546 100, 560 100',
    'bom-v1>change-order-v1': 'M 286 190 C 334 190, 314 255, 384 255 L 740 255',
  },
  edge: ([x1, y1], [x2, y2], half) => {
    const mid = (x1 + x2) / 2;
    return `M ${x1 + half} ${y1} C ${mid} ${y1}, ${mid} ${y2}, ${x2 - half - 6} ${y2}`;
  },
  spare: (i) => [830, 40 + i * 70],
};

const TALL = {
  className: 'sgraph__svg--tall',
  size: [352, 500],
  node: 142,
  source: {text: [98, 18], path: 'M 176 26 L 176 47'},
  at: {
    'bom-v1': [176, 82],
    'rfi-v1': [90, 196],
    'quote-v1': [262, 196],
    'estimate-v1': [176, 292],
    'schedule-v1': [176, 380],
    'change-order-v1': [176, 468],
  },
  routes: {
    'bom-v1>schedule-v1': 'M 105 82 L 14 82 C 4 82, 0 86, 0 96 L 0 366 C 0 376, 4 380, 14 380 L 99 380',
    'bom-v1>change-order-v1': 'M 247 82 L 338 82 C 348 82, 352 86, 352 96 L 352 454 C 352 464, 348 468, 338 468 L 253 468',
    'bom-v1>estimate-v1': 'M 176 111 L 176 257',
    'bom-v1>rfi-v1': 'M 140 111 C 140 140, 90 132, 90 161',
    'bom-v1>quote-v1': 'M 212 111 C 212 140, 262 132, 262 161',
  },
  edge: ([x1, y1], [x2, y2]) => `M ${x1} ${y1 + NODE_H / 2} L ${x2} ${y2 - NODE_H / 2 - 6}`,
  spare: (i) => [81 + (i % 2) * 190, 556 + Math.floor(i / 2) * 80],
};

function Drawing({layout, ids, edges, producedBy, sourced, label}) {
  const {size, node, source, routes} = layout;
  const at = {...layout.at};
  ids.filter((id) => !at[id]).forEach((id, i) => {
    at[id] = layout.spare(i);
  });
  const height = Math.max(size[1], ...ids.map((id) => at[id][1] + NODE_H / 2 + 4));
  const arrow = `sgraph-arrow-${layout.className}`;
  return (
    <svg viewBox={`-4 0 ${size[0] + 8} ${height}`} className={`sgraph__svg ${layout.className}`} role="img" aria-label={label}>
      <defs>
        <marker id={arrow} viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto">
          <path d="M 0 0 L 10 5 L 0 10 z" className="sgraph__arrowhead" />
        </marker>
      </defs>
      {sourced ? (
        <>
          <text x={source.text[0]} y={source.text[1]} className="sgraph__source">
            {layout === WIDE ? (
              <>
                Drawings
                <tspan x={source.text[0]} dy="17">
                  and specs
                </tspan>
              </>
            ) : (
              'Drawings and specs'
            )}
          </text>
          <path d={source.path} className="sgraph__edge sgraph__edge--source" markerEnd={`url(#${arrow})`} />
        </>
      ) : null}
      {edges.map((e) => (
        <path
          key={e.key}
          d={routes[`${e.from}>${e.to}`] || layout.edge(at[e.from], at[e.to], node / 2)}
          className="sgraph__edge"
          markerEnd={`url(#${arrow})`}
        />
      ))}
      {ids.map((id) => {
        const [cx, cy] = at[id];
        const via = (producedBy[id] || []).join(', ');
        return (
          <Link key={id} to={`/docs/schemas/${id}`} className="sgraph__node">
            <rect x={cx - node / 2} y={cy - NODE_H / 2} width={node} height={NODE_H} className="sgraph__box" />
            <text x={cx} y={cy - 3} textAnchor="middle" className="sgraph__id">
              {id}
            </text>
            {via ? (
              <text x={cx} y={cy + 16} textAnchor="middle" className="sgraph__via">
                {via}
              </text>
            ) : null}
          </Link>
        );
      })}
    </svg>
  );
}

export default function SchemaGraph() {
  const {schemas, taskTypes} = usePluginData('taco-spec');
  const ids = Object.keys(schemas);

  const edges = [];
  const producedBy = {};
  for (const t of taskTypes) {
    const out = t.outputSchema;
    if (!out || !schemas[out]) continue;
    (producedBy[out] = producedBy[out] || []).push(t.id);
    for (const input of t.inputSchemas) {
      if (schemas[input] && input !== out) {
        edges.push({from: input, to: out, task: t.id, key: `${input}-${out}-${t.id}`});
      }
    }
  }
  const drawing = {
    ids,
    edges,
    producedBy,
    sourced: taskTypes.some((t) => t.outputSchema === 'bom-v1' && t.inputSchemas.length === 0),
    label: `How TACO schemas feed each other. ${edges.map((e) => `${e.from} feeds ${e.to} through ${e.task}`).join('. ')}.`,
  };

  return (
    <figure className="sgraph">
      <div className="sgraph__frame">
        <Drawing layout={WIDE} {...drawing} />
        <Drawing layout={TALL} {...drawing} />
      </div>
      <figcaption className="sgraph__caption">
        Each box is a schema, labelled with the task type that produces it. Arrows show
        which schemas a task type reads. Generated from the task-type table in the spec.
      </figcaption>
    </figure>
  );
}
