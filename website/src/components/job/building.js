/**
 * The building the job changes, drawn as an exploded axonometric: a white model
 * with black lines, and every piece this change adds in the color of the trade
 * that adds it. Plain three.js, no React, and only loaded in the browser.
 *
 * ``update(t, state)`` draws one moment of a recorded run. The scene keeps no
 * history, so time can jump in either direction.
 */

import {
  BackSide,
  BoxGeometry,
  Color,
  CylinderGeometry,
  Float32BufferAttribute,
  Group,
  Mesh,
  MeshBasicMaterial,
  OrthographicCamera,
  EdgesGeometry,
  Quaternion,
  Scene,
  SphereGeometry,
  Vector3,
  WebGLRenderer,
} from 'three';
import {LineMaterial} from 'three/examples/jsm/lines/LineMaterial.js';
import {LineSegments2} from 'three/examples/jsm/lines/LineSegments2.js';
import {LineSegmentsGeometry} from 'three/examples/jsm/lines/LineSegmentsGeometry.js';
import {mergeGeometries} from 'three/examples/jsm/utils/BufferGeometryUtils.js';

const LEVEL = [0, 5.6, 11.2]; // level 1, level 2, roof
const X = 8;
const Z = 5;
const [L1, L2, ROOF] = LEVEL;
const CEILING = L2 + 2.7;
const RISER = [-7.2, -4.1];

/** Whose work each piece is. */
const TRADE_OF = {
  rtu: 'mechanical',
  duct: 'mechanical',
  'room-cooling': 'mechanical',
  feeder: 'electrical',
  joists: 'structural',
  cores: 'structural',
  heads: 'fire-protection',
  ceiling: 'architectural',
  drain: 'plumbing',
};

const clamp = (v) => Math.min(1, Math.max(0, v));
const ease = (v) => 1 - (1 - clamp(v)) ** 3;

/** Where each trade's label points. */
const ANCHORS = {
  mechanical: [4, ROOF + 3, 1.4],
  structural: [6.2, ROOF - 0.4, -2.2],
  electrical: [RISER[0], ROOF + 0.25, RISER[1]],
  'fire-protection': [-1.4, CEILING - 0.4, 4],
  architectural: [7.4, CEILING - 0.9, 1.6],
  plumbing: [-1.2, L1 - 0.2, 5],
};

/** With labels outside the building, this one is reached from the right. */
const SPRINKLER_AT_THE_EDGE = [6, CEILING - 0.4, 4.3];

/** How one trade's work reaches the next: request kind -> path through the building. */
const RIPPLES = {
  'circuit-load': [[4, ROOF + 0.3, 1.4], [4, ROOF + 0.3, RISER[1]], [RISER[0], ROOF + 0.3, RISER[1]], [RISER[0], L1 + 1.6, RISER[1]]],
  'steel-load': [[4, ROOF + 1.4, 1.4], [4, ROOF - 0.5, 1.4], [6.5, ROOF - 0.5, 4.2]],
  'sprinkler-moves': [[4, ROOF, 1.4], [4, CEILING, 1.4], [4, CEILING, 3.6], [-4, CEILING, 3.6]],
  'room-heat': [[-6.6, L1 + 1.6, -4], [-4.4, L1 + 2.3, -4], [-4.4, L1 + 2.3, -2.6]],
  'ceiling-removal': [[6.5, ROOF - 0.5, 3], [6.5, CEILING - 0.7, 3], [3, CEILING - 0.7, 0]],
  'drain-flow': [[-4.4, L1 + 2, -2.6], [-3, L1 + 0.3, -2.6], [-3, L1 + 0.3, 3.4]],
  'floor-cores': [[-3, L1 + 0.3, 0], [-3, L1 + 0.3, 3.4], [-1.2, L1 + 0.3, 3.4]],
};

function shade(geometry, base) {
  // Paper tones by direction, like a rendered elevation: top lightest.
  const normals = geometry.getAttribute('normal');
  const tones = [];
  for (let i = 0; i < normals.count; i++) {
    const up = normals.getY(i);
    const side = Math.abs(normals.getX(i));
    tones.push(up > 0.5 ? base : up < -0.5 ? base + 2 : side > 0.5 ? base + 1.4 : base + 0.7);
  }
  geometry.setAttribute('tone', new Float32BufferAttribute(tones, 1));
  return geometry;
}

function box(w, h, d, x, y, z) {
  // y is the underside, because things stand on floors.
  return new BoxGeometry(w, h, d).translate(x, y + h / 2, z);
}

function scallops(x, z, w, d, y) {
  // A revision cloud: arcs around a rectangle.
  const points = [];
  const side = (ax, az, bx, bz) => {
    const n = Math.max(2, Math.round(Math.hypot(bx - ax, bz - az) / 0.95));
    const [ux, uz] = [(bx - ax) / n, (bz - az) / n];
    for (let i = 0; i < n; i++) {
      for (let k = 0; k <= 7; k++) {
        const f = k / 7;
        const bulge = Math.sin(Math.PI * f) * 0.38;
        const len = Math.hypot(ux, uz);
        points.push([ax + ux * (i + f) + (uz / len) * bulge, y, az + uz * (i + f) - (ux / len) * bulge]);
      }
    }
  };
  side(x - w, z - d, x + w, z - d);
  side(x + w, z - d, x + w, z + d);
  side(x + w, z + d, x - w, z + d);
  side(x - w, z + d, x - w, z - d);
  return points;
}

const pairs = (points) => points.slice(1).flatMap((p, i) => [...points[i], ...p]);

export function createBuilding(canvas, {onLabels, still = false}) {
  const renderer = new WebGLRenderer({canvas, antialias: true, alpha: true, preserveDrawingBuffer: still});
  const scene = new Scene();
  const camera = new OrthographicCamera(-1, 1, 1, -1, 0.1, 200);
  const root = new Group();
  scene.add(root);

  const lineMaterials = [];
  const line = (width, extra = {}) => {
    const m = new LineMaterial({linewidth: width, transparent: true, ...extra});
    lineMaterials.push(m);
    return m;
  };
  const M = {
    paper: new MeshBasicMaterial({vertexColors: true, polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1}),
    ink: line(1.3),
    faint: line(1, {opacity: 0.45}),
    dashed: line(1.2, {dashed: true, dashSize: 0.28, gapSize: 0.2}),
    partInk: line(1.7),
    cloud: line(2.6),
    trail: line(3),
    dot: new MeshBasicMaterial(),
    silhouette: new MeshBasicMaterial({side: BackSide}),
  };
  const T = Object.fromEntries(
    [...new Set(Object.values(TRADE_OF))].map((id) => [
      id,
      new MeshBasicMaterial({vertexColors: true, polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1}),
    ]),
  );
  const paint = (id) => T[TRADE_OF[id]];

  const segments = (positions, material) => {
    const g = new LineSegmentsGeometry();
    g.setPositions(positions);
    const l = new LineSegments2(g, material);
    l.computeLineDistances();
    l.frustumCulled = false;
    return l;
  };
  const toned = []; // geometries whose colors follow the theme
  const solid = (geometries, material, edges, base = 0) => {
    const merged = mergeGeometries(geometries.map((g) => shade(g.index ? g.toNonIndexed() : g, base)));
    merged.deleteAttribute('uv');
    toned.push([merged, material]);
    const group = new Group();
    group.add(new Mesh(merged, material));
    if (edges) {
      const positions = geometries.flatMap((g) => [...new EdgesGeometry(g, 25).getAttribute('position').array]);
      group.add(segments(positions, edges));
    }
    return group;
  };

  /* ---------- What was there before ---------- */

  const slabs = [
    box(2 * X, 0.28, 2 * Z, 0, L1 - 0.28, 0),
    box(2 * X, 0.28, 2 * Z, 0, L2 - 0.28, 0),
    // The roof deck is cut open over the bay where the steel is reinforced.
    box(8.4, 0.28, 2 * Z, -3.8, ROOF - 0.28, 0),
    box(7.6, 0.28, 2.4, 4.2, ROOF - 0.28, -3.8),
  ];
  root.add(solid(slabs, M.paper, M.ink));

  const columns = [];
  for (const x of [-7.7, -2.6, 2.6, 7.7]) {
    for (const z of [-4.7, 4.7]) {
      for (const y of [L1, L2]) columns.push(box(0.3, 3, 0.3, x, y, z));
    }
  }
  root.add(solid(columns, M.paper, M.ink));

  // The floors are pulled apart; dashed lines show where they belong.
  const pull = [];
  for (const x of [-7.7, 7.7]) {
    for (const z of [-4.7, 4.7]) {
      for (const y of [L1, L2]) pull.push(x, y + 3, z, x, y + 5.32, z);
    }
  }
  root.add(segments(pull, M.dashed));

  const rooms = [];
  const wall = (y, ax, az, bx, bz, h = 1.1) => {
    const w = Math.abs(bx - ax) || 0.12;
    const d = Math.abs(bz - az) || 0.12;
    rooms.push(box(w, h, d, (ax + bx) / 2, y, (az + bz) / 2));
  };
  wall(L1, -3.4, -4.9, -3.4, -1.4);
  wall(L1, -7.9, -1.4, -5, -1.4);
  wall(L1, 1, -4.9, 1, -0.6);
  wall(L1, 1, -0.6, 5, -0.6);
  wall(L1, 1.6, 1.6, 7.9, 1.6);
  wall(L1, 4.6, 1.6, 4.6, 4.4);
  wall(L2, -4, -4.9, -4, -1.8);
  wall(L2, -4, -1.8, -0.6, -1.8);
  wall(L2, 1.4, -1.8, 7.9, -1.8);
  wall(L2, -7.9, 1.8, -2, 1.8);
  wall(L2, 0.4, 1.8, 0.4, 4.4);
  root.add(solid(rooms, M.paper, M.faint));

  const joists = [];
  for (let x = 0.9; x <= 7.7; x += 0.85) joists.push(box(0.1, 0.42, 7.4, x, ROOF - 0.7, 1.2));
  root.add(solid([...joists, box(7.6, 0.5, 0.16, 4.2, ROOF - 0.78, 4.9)], M.paper, M.ink));

  root.add(
    solid(
      [
        box(2.8, 1.3, 2, -4.2, ROOF, -1.4), // RTU-1
        box(0.7, 0.5, 0.7, -1.2, ROOF, 2.8),
        box(0.7, 0.5, 0.7, -6.4, ROOF, 2.6),
        box(0.35, 1.9, 0.9, -7, L1, -4.2), // panels in the electrical room
        box(0.35, 1.9, 0.7, -7, L1, -3.1),
        box(9, 0.42, 0.62, -2.6, CEILING, -0.6), // supply duct
        box(0.42, 0.3, 2.4, -5.4, CEILING, 0.9),
        box(0.42, 0.3, 2.4, -2.2, CEILING, 0.9),
      ],
      M.paper,
      M.ink,
    ),
  );
  root.add(
    segments(
      [
        [[-7.6, CEILING + 0.2, 3.6], [7.4, CEILING + 0.2, 3.6]],
        ...[-6, -3.6, -1.2, 1.2, 3.6, 6].map((x) => [[x, CEILING + 0.2, 2.6], [x, CEILING + 0.2, 4.4]]),
      ].flatMap(pairs),
      M.ink,
    ),
  );

  // The unit that goes: only its outline stays.
  const oldUnit = segments([...new EdgesGeometry(box(2.2, 1.1, 1.6, 4, ROOF, 1.4)).getAttribute('position').array], M.dashed);
  const oldUnitSolid = solid([box(2.2, 1.1, 1.6, 4, ROOF, 1.4)], M.paper, M.ink);
  root.add(oldUnit, oldUnitSolid);

  const cloud = segments(pairs(scallops(4, 1.4, 2.5, 2.1, ROOF + 0.04)), M.cloud);
  const cloudCount = cloud.geometry.instanceCount;
  root.add(cloud);

  /* ---------- What the change adds, by work item ---------- */

  const parts = {};
  const part = (id, object, apply) => {
    object.visible = false;
    root.add(object);
    (parts[id] ??= []).push({object, apply});
  };
  const rise = (id, geometry, y) => {
    const g = solid([geometry.translate(0, -y, 0)], paint(id), M.partInk);
    g.position.y = y;
    part(id, g, (p) => g.scale.set(1, Math.max(0.001, p), 1));
  };
  /** A run of pipe or duct that grows from its first point. */
  const run = (id, points, w, h = w, round = false) => {
    const lengths = points.slice(1).map((p, i) => new Vector3(...p).distanceTo(new Vector3(...points[i])));
    const total = lengths.reduce((a, b) => a + b, 0);
    let before = 0;
    lengths.forEach((length, i) => {
      const from = new Vector3(...points[i]);
      const along = new Vector3(...points[i + 1]).sub(from).normalize();
      const geometry = round
        ? new CylinderGeometry(w, w, length, 10).rotateX(Math.PI / 2).translate(0, 0, length / 2)
        : new BoxGeometry(w, h, length).translate(0, 0, length / 2);
      const g = solid([geometry], paint(id), round ? null : M.partInk);
      // A pipe has no edges to draw, so a slightly thicker black one stands behind it.
      if (round) g.add(new Mesh(new CylinderGeometry(w + 0.07, w + 0.07, length + 0.1, 10).rotateX(Math.PI / 2).translate(0, 0, length / 2), M.silhouette));
      g.position.copy(from);
      g.quaternion.copy(new Quaternion().setFromUnitVectors(new Vector3(0, 0, 1), along));
      const [start, share] = [before / total, length / total];
      part(id, g, (p) => {
        const own = clamp((p - start) / share);
        g.visible = own > 0;
        g.scale.set(1, 1, Math.max(0.001, own));
      });
      before += length;
    });
  };

  const unit = solid(
    [
      box(3.5, 1.7, 2.5, 4, ROOF, 1.4),
      box(1.1, 0.22, 1.1, 3.1, ROOF + 1.7, 1.4),
      box(1.1, 0.22, 1.1, 4.9, ROOF + 1.7, 1.4),
    ],
    paint('rtu'),
    M.partInk,
  );
  part('rtu', unit, (p) => {
    unit.position.y = (1 - p) * 5;
  });
  run('duct', [[4, ROOF - 0.1, 0.2], [4, CEILING + 0.35, 0.2], [4, CEILING + 0.35, -0.6], [1.9, CEILING + 0.35, -0.6]], 0.95, 0.75);
  run('feeder', [[-7, L1 + 1.9, RISER[1]], [RISER[0], ROOF + 0.2, RISER[1]], [4, ROOF + 0.2, RISER[1]], [4, ROOF + 0.2, 0.1]], 0.1, 0.1, true);
  rise('feeder', box(0.5, 2.1, 0.9, -7, L1, -2.1), L1);
  for (const x of [2.6, 4.3, 6]) run('joists', [[x, ROOF - 0.42, -2.4], [x, ROOF - 0.42, 4.8]], 0.26, 0.62);
  rise('room-cooling', box(1.3, 0.55, 0.6, -4.3, L1 + 1.9, -3), L1 + 1.9);
  run('drain', [[-4.3, L1 + 1.9, -2.6], [-3, L1 + 1.9, -2.6], [-3, L1 + 0.12, -2.6], [-3, L1 + 0.12, 3.4], [-1.2, L1 + 0.12, 3.4], [-1.2, L1 - 1.8, 3.4]], 0.1, 0.1, true);
  for (const x of [-2.1, -1.2, -0.3]) {
    const g = solid([new CylinderGeometry(0.34, 0.34, 0.1, 20).translate(x, L1 + 0.06, 4.1)], paint('cores'), M.partInk);
    part('cores', g, () => {});
  }
  [-6, -3.6, -1.2, 1.2, 3.6, 6].forEach((x) => {
    const g = solid(
      [
        new CylinderGeometry(0.34, 0.18, 0.18, 14).translate(x, CEILING - 0.42, 4.2),
      ],
      paint('heads'),
      M.partInk,
    );
    g.add(segments([x, CEILING + 0.2, 4.2, x, CEILING - 0.36, 4.2], M.ink));
    part('heads', g, (p) => {
      g.position.y = (1 - p) * 0.8;
    });
  });
  // Ceiling to open: a hatched field under the duct.
  const hatch = [];
  const [hx0, hx1, hz0, hz1] = [1.6, 7.2, -1.5, 1.5];
  for (let k = hx0 - (hz1 - hz0); k < hx1; k += 0.42) {
    const a = Math.max(k, hx0);
    const b = Math.min(k + (hz1 - hz0), hx1);
    if (b > a) hatch.push(a, CEILING - 0.75, hz0 + (a - k), b, CEILING - 0.75, hz0 + (b - k));
  }
  const y = CEILING - 0.75;
  hatch.push(...pairs([[hx0, y, hz0], [hx1, y, hz0], [hx1, y, hz1], [hx0, y, hz1], [hx0, y, hz0]]));
  const opening = solid([box(hx1 - hx0, 0.06, hz1 - hz0, (hx0 + hx1) / 2, y - 0.08, (hz0 + hz1) / 2)], paint('ceiling'), null);
  part('ceiling', opening, () => {});
  const field = segments(hatch, M.partInk);
  const fieldCount = field.geometry.instanceCount;
  part('ceiling', field, (p) => {
    field.geometry.instanceCount = Math.ceil(fieldCount * p);
  });

  /* ---------- Requests on their way ---------- */

  const ripples = Object.fromEntries(
    Object.entries(RIPPLES).map(([kind, points]) => {
      const vectors = points.map((p) => new Vector3(...p));
      const lengths = vectors.slice(1).map((v, i) => v.distanceTo(vectors[i]));
      const group = new Group();
      const trail = segments(new Array(6 * lengths.length).fill(0), M.trail);
      const dot = new Mesh(new SphereGeometry(0.2, 16, 12), M.dot);
      trail.renderOrder = 5;
      dot.renderOrder = 6;
      group.add(trail, dot);
      group.visible = false;
      root.add(group);
      return [kind, {vectors, lengths, total: lengths.reduce((a, b) => a + b, 0), group, trail, dot}];
    }),
  );
  M.trail.depthTest = false;
  M.dot.depthTest = false;

  function drawRipple(r, progress) {
    let left = r.total * ease(progress);
    const positions = [];
    const tip = r.vectors[0].clone();
    r.lengths.forEach((length, i) => {
      const part_ = clamp(left / length);
      const end = r.vectors[i].clone().lerp(r.vectors[i + 1], part_);
      positions.push(...r.vectors[i].toArray(), ...end.toArray());
      if (part_ > 0) tip.copy(end);
      left -= length;
    });
    r.trail.geometry.setPositions(positions);
    r.dot.position.copy(tip);
  }

  /* ---------- Theme, camera, drawing ---------- */

  function theme() {
    const css = getComputedStyle(canvas);
    const get = (name) => new Color(css.getPropertyValue(name).trim());
    const paper = new Color('#ffffff');
    const ink = new Color('#000000');
    const trades = new Map(Object.entries(T).map(([id, material]) => [material, get(`--${id}`)]));
    for (const [geometry, material] of toned) {
      const tones = geometry.getAttribute('tone');
      const colors = [];
      const base = trades.get(material) ?? paper;
      const step = trades.has(material) ? 0.12 : 0.06;
      for (let i = 0; i < tones.count; i++) {
        const c = base.clone().lerp(ink, tones.getX(i) * step);
        colors.push(c.r, c.g, c.b);
      }
      geometry.setAttribute('color', new Float32BufferAttribute(colors, 3));
    }
    for (const m of [M.ink, M.faint, M.dashed, M.partInk, M.cloud, M.trail, M.dot, M.silhouette]) m.color.copy(ink);
  }

  let size = [1, 1];
  function resize() {
    const {clientWidth: w, clientHeight: h} = canvas;
    if (!w || !h) return;
    size = [w, h];
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.setSize(w, h, false);
    const span = Math.max(21.5, 20.2 * (w / h)); // keep both width and height in view
    // Most labels stand to the right of the building, so it sits left of the middle.
    const shift = w > 600 ? span * 0.055 : 0;
    camera.left = -span / 2 + shift;
    camera.right = span / 2 + shift;
    camera.top = ((span / 2) * h) / w;
    camera.bottom = -camera.top;
    camera.updateProjectionMatrix();
  }

  const centre = new Vector3(0, 6.2, 0);
  function aim(yaw) {
    const a = Math.PI / 4 - 0.1 + yaw;
    const elevation = 0.5;
    camera.position.set(
      centre.x + Math.sin(a) * Math.cos(elevation) * 60,
      centre.y + Math.sin(elevation) * 60,
      centre.z + Math.cos(a) * Math.cos(elevation) * 60,
    );
    camera.lookAt(centre);
    camera.updateMatrixWorld();
  }

  const projected = new Vector3();
  const onScreen = (point) => {
    projected.set(...point).project(camera);
    return [((projected.x + 1) / 2) * size[0], ((1 - projected.y) / 2) * size[1]];
  };

  /** The outline of the building at rest, so that labels can stand clear of it. */
  function outline() {
    aim(0);
    const corners = [-X, X].flatMap((x) => [-Z, Z].flatMap((z) => [L1 - 0.4, ROOF].map((y) => onScreen([x, y, z]))));
    const xs = corners.map((c) => c[0]);
    const ys = corners.map((c) => c[1]);
    return {left: Math.min(...xs), right: Math.max(...xs), top: Math.min(...ys), bottom: Math.max(...ys)};
  }

  function update(t, state, yaw = 0) {
    aim(yaw);
    const cloudGrows = ease(t / 0.7);
    cloud.geometry.instanceCount = Math.ceil(cloudCount * cloudGrows);
    cloud.visible = cloudGrows > 0;

    const unitAt = state.parts.rtu;
    oldUnitSolid.visible = unitAt === undefined || t < unitAt + 0.05;
    oldUnit.visible = unitAt !== undefined && t < unitAt + 0.5;

    for (const [id, pieces] of Object.entries(parts)) {
      const at = state.parts[id];
      const p = at === undefined ? 0 : ease((t - at) / 0.75);
      for (const piece of pieces) {
        piece.object.visible = p > 0;
        if (p > 0) piece.apply(p);
      }
    }
    for (const r of Object.values(ripples)) r.group.visible = false;
    for (const ask of Object.values(state.asks)) {
      if (ask.firm) continue;
      for (const n of ask.needs) {
        const r = ripples[n.kind];
        if (!r) continue;
        r.group.visible = true;
        drawRipple(r, (t - ask.t) / 0.55);
      }
    }
    renderer.render(scene, camera);
    if (onLabels) {
      const spots = {};
      for (const [id, anchor] of Object.entries(ANCHORS)) spots[id] = onScreen(anchor);
      onLabels(spots, onScreen(SPRINKLER_AT_THE_EDGE), outline);
    }
  }

  theme();
  resize();
  return {
    update,
    resize,
    dispose() {
      renderer.dispose();
      scene.traverse((o) => o.geometry?.dispose());
      [...Object.values(M), ...Object.values(T)].forEach((m) => m.dispose());
    },
  };
}

/** Lets a caller find out cheaply whether the scene can run at all. */
export function supported() {
  try {
    const probe = document.createElement('canvas');
    return Boolean(probe.getContext('webgl2'));
  } catch {
    return false;
  }
}

