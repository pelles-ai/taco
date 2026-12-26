/**
 * The job site at dusk. One building, seen from a row of camera stops: the
 * first screen, the six steps of the job, and the two sections after it.
 * `goTo(3.5)` is halfway between stops 3 and 4; everything else follows.
 */
import * as THREE from 'three';
import {EffectComposer} from 'three/examples/jsm/postprocessing/EffectComposer.js';
import {OutputPass} from 'three/examples/jsm/postprocessing/OutputPass.js';
import {RenderPass} from 'three/examples/jsm/postprocessing/RenderPass.js';
import {UnrealBloomPass} from 'three/examples/jsm/postprocessing/UnrealBloomPass.js';

import {STACKED} from '@site/src/data/home-story';
import {D, H, W, buildSite} from './site';

const TRADES = ['mechanical', 'electrical', 'structural', 'fire-protection', 'architectural', 'plumbing'];

/** Whose work is lit at each stop. */
const LIT = [
  [],
  ['mechanical'],
  ['mechanical', 'electrical', 'structural', 'fire-protection'],
  ['mechanical', 'electrical', 'structural', 'fire-protection', 'architectural'],
  TRADES,
  TRADES,
  TRADES,
  // The lesson: one agent, its tools, a second agent, their message, all nine, the recap.
  ['electrical'],
  ['electrical'],
  ['electrical'],
  ['electrical'],
  TRADES,
  TRADES,
  ['mechanical'],
];
/** The last stop, once the visitor approves the feeder. */
const LIT_APPROVED = ['mechanical', 'electrical'];
const DECIDE = LIT.length - 1;

/** How bright the work lights are at each stop. */
const WORK = [0.75, 0.28, 0.38, 0.48, 0.58, 1, 1, 1, 0.16, 0.1, 0.16, 0.1, 0.4, 0.3, 0.06];

/** Camera position and what it looks at, for each stop. */
const CAMERA = [
  [[72, 20, 92], [2, 13, 0]],
  [[58, 30, 66], [6, 16.5, 1]],
  [[64, 16, 72], [2, 12.5, 1]],
  [[52, 10, 80], [0, 10.5, 1]],
  [[40, 14, 88], [0, 10, 0]],
  [[66, 34, 78], [0, 10, 0]],
  [[80, 24, 100], [0, 11.5, 0]],
  [[86, 11, 92], [0, 11.5, 0]],
  [[2, 15, 68], [-15.5, 10.5, 4]],
  [[-6, 13, 62], [-16, 9, 6]],
  [[22, 11, 88], [-7, 8, 6]],
  [[30, 13, 92], [-3, 8.5, 5]],
  [[46, 30, 112], [-2, 8.5, 4]],
  [[56, 32, 112], [0, 9, 3]],
  [[24, 13, 88], [-9, 9.5, 0]],
].map(([from, to]) => [new THREE.Vector3(...from), new THREE.Vector3(...to)]);

const PHONE = 800;

function materials() {
  const paint = (color, more) => new THREE.MeshStandardMaterial({color, roughness: 0.8, ...more});
  const m = {
    slab: paint(0x5b6470),
    slabEdge: paint(0x2c333c),
    steel: paint(0x39424e, {metalness: 0.35, roughness: 0.55}),
    concrete: paint(0x666e78),
    wall: paint(0x8a8f96),
    glass: new THREE.MeshStandardMaterial({
      color: 0x9fc0dc,
      transparent: true,
      opacity: 0.1,
      roughness: 0.35,
      metalness: 0.3,
      depthWrite: false,
    }),
    mullion: paint(0x232a33, {metalness: 0.5, roughness: 0.4}),
    lamp: paint(0x222222, {emissive: 0xffc27a}),
    unit: paint(0x7b858f),
    unitDark: paint(0x2b323b),
    newUnit: paint(0xb9c0c6, {emissive: 0xffb566}),
    newUnitDark: paint(0x343b44),
    person: paint(0x20262d),
    vest: paint(0xff8a2a, {emissive: 0xff7a1a, emissiveIntensity: 0.25}),
    hat: paint(0xf4f4f0),
    crane: paint(0x8d97a1, {metalness: 0.3}),
    ground: paint(0x2a323c, {roughness: 0.95}),
  };
  for (const id of TRADES) {
    m[id] = paint(0x4b5561, {emissive: 0xffa94d, emissiveIntensity: 0, metalness: 0.3, roughness: 0.5});
  }
  return m;
}

/** Warm at the horizon, deep blue overhead, brightest where the sun went down. */
function makeSky() {
  return new THREE.Mesh(
    new THREE.SphereGeometry(500, 48, 32),
    new THREE.ShaderMaterial({
      side: THREE.BackSide,
      depthWrite: false,
      fog: false,
      uniforms: {
        high: {value: new THREE.Color(0x101a2b)},
        middle: {value: new THREE.Color(0x54627f)},
        horizon: {value: new THREE.Color(0xd98a5b)},
      },
      vertexShader: `
        varying vec3 dir;
        void main() {
          dir = normalize(position);
          gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
        }`,
      fragmentShader: `
        varying vec3 dir;
        uniform vec3 high, middle, horizon;
        void main() {
          float sun = 0.55 + 0.45 * smoothstep(-0.9, 0.6, dot(normalize(dir.xz), normalize(vec2(0.55, -0.85))));
          vec3 c = mix(horizon * sun, middle, smoothstep(-0.03, 0.2, dir.y));
          c = mix(c, high, smoothstep(0.1, 0.42, dir.y));
          // A little noise keeps the gradient from showing bands.
          c += (fract(sin(dot(gl_FragCoord.xy, vec2(12.9898, 78.233))) * 43758.5453) - 0.5) / 180.0;
          gl_FragColor = vec4(c, 1.0);
        }`,
    }),
  );
}

/** The city behind the site, always the same one. */
function makeCity() {
  let seed = 11;
  const random = () => (seed = (seed * 48271) % 2147483647) / 2147483647;
  const block = new THREE.BoxGeometry(1, 1, 1);
  const towers = new THREE.InstancedMesh(block, new THREE.MeshBasicMaterial({color: 0x2a2c3a}), 240);
  const windows = new THREE.InstancedMesh(block, new THREE.MeshBasicMaterial({color: 0xc79a78, fog: false}), 1200);
  const o = new THREE.Object3D();
  let lit = 0;
  for (let i = 0; i < towers.count; i++) {
    const angle = -2.95 + random() * 2.9;
    const far = 240 + random() * 110;
    const height = 4 + random() * random() * 34;
    const width = 8 + random() * 13;
    o.position.set(Math.cos(angle) * far, height / 2, Math.sin(angle) * far);
    o.rotation.set(0, -angle, 0);
    o.scale.set(width, height, width);
    o.updateMatrix();
    towers.setMatrixAt(i, o.matrix);
    for (let j = 0; j < 5; j++) {
      if (random() < 0.3) continue;
      const near = far - width / 2 - 0.3;
      const across = (random() - 0.5) * width * 0.8;
      o.position.set(
        Math.cos(angle) * near - Math.sin(angle) * across,
        1 + random() * (height - 2),
        Math.sin(angle) * near + Math.cos(angle) * across,
      );
      o.scale.set(0.2, 0.55, 0.7);
      o.updateMatrix();
      windows.setMatrixAt(lit++, o.matrix);
    }
  }
  windows.count = lit;
  towers.frustumCulled = windows.frustumCulled = false;
  return [towers, windows];
}

/** Throws when the browser has no WebGL, or would draw this without a graphics card. */
export function createScene(canvas) {
  const context = canvas.getContext('webgl2', {
    alpha: false,
    antialias: false,
    powerPreference: 'high-performance',
    failIfMajorPerformanceCaveat: true,
  });
  if (!context) throw new Error('No hardware WebGL 2');
  const small = window.innerWidth <= PHONE;

  const renderer = new THREE.WebGLRenderer({canvas, context});
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.05;
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFShadowMap;
  // Only the new unit moves, so the shadows are redrawn only while it does.
  renderer.shadowMap.autoUpdate = false;
  renderer.shadowMap.needsUpdate = true;
  let ratio = Math.min(small ? 1.5 : 1.35, window.devicePixelRatio);

  const scene = new THREE.Scene();
  const sky = makeSky();
  const pmrem = new THREE.PMREMGenerator(renderer);
  const only = new THREE.Scene();
  only.add(sky);
  const reflected = pmrem.fromScene(only, 0, 0.1, 900);
  pmrem.dispose();
  scene.environment = reflected.texture;
  scene.environmentIntensity = 0.5;
  scene.fog = new THREE.Fog(0x6d5c63, 130, 420);
  scene.add(sky, ...makeCity());

  const paint = materials();
  const {group, unit} = buildSite(paint);
  scene.add(group);

  const sunset = new THREE.DirectionalLight(0xffb48a, 1.1);
  sunset.position.set(70, 26, -80);
  const evening = new THREE.DirectionalLight(0x8fb0e8, 0.8);
  evening.position.set(-50, 60, 70);
  evening.castShadow = true;
  evening.shadow.mapSize.setScalar(small ? 2048 : 4096);
  Object.assign(evening.shadow.camera, {left: -55, right: 55, top: 55, bottom: -55, near: 1, far: 260});
  evening.shadow.bias = -0.0006;
  evening.shadow.normalBias = 0.06;
  scene.add(sunset, evening);

  // Work lights: a row on each floor, a little uneven like on a real site.
  const row = small ? 2 : 4;
  const lights = [];
  for (let floor = 0; floor < 4; floor++) {
    for (let i = 0; i < row; i++) {
      const light = new THREE.PointLight(0xffb86b, 0, small ? 26 : 17, 1.7);
      light.position.set(-W / 2 + (W / row) * (i + 0.5), floor * 4.3 + 2.7, 3);
      light.userData.power = (26 + ((floor * 7 + i * 5) % 4) * 7) * (small ? 1.5 : 1);
      lights.push(light);
      scene.add(light);
    }
  }

  const camera = new THREE.PerspectiveCamera(27, 1, 1, 900);
  const target = new THREE.WebGLRenderTarget(4, 4, {type: THREE.HalfFloatType, samples: 4});
  const composer = new EffectComposer(renderer, target);
  composer.addPass(new RenderPass(scene, camera));
  composer.addPass(new UnrealBloomPass(new THREE.Vector2(4, 4), 0.42, 0.7, 0.82));
  composer.addPass(new OutputPass());

  let goal = 0;
  let approved = false;
  let live = null;
  let time = 0;
  const pointer = {x: 0, y: 0};
  // What is on screen, always on its way to what it should be.
  const now = {stop: 0, drop: 0, work: WORK[0], unit: 0, x: 0, y: 0, ...Object.fromEntries(TRADES.map((id) => [id, 0]))};

  function resize() {
    const w = canvas.clientWidth;
    const h = canvas.clientHeight;
    if (!w || !h) return;
    renderer.setPixelRatio(ratio);
    renderer.setSize(w, h, false);
    composer.setPixelRatio(ratio);
    composer.setSize(w, h);
    const wide = w / h > 1.15;
    camera.aspect = w / h;
    camera.fov = wide ? 27 : w / h > 0.8 ? 33 : 44;
    // Beside the words, the building stands to the right of the middle.
    camera.setViewOffset(w, h, wide && !window.matchMedia(STACKED).matches ? -w * 0.2 : 0, 0, w, h);
    camera.updateProjectionMatrix();
  }

  function advance(dt) {
    const stop = Math.max(0, Math.min(DECIDE, Math.round(goal)));
    const lit = live ? live.lit : stop === DECIDE && approved ? LIT_APPROVED : LIT[stop];
    const ease = 1 - Math.exp(-dt * 3.2);
    const toward = (key, value, by = ease) => {
      now[key] += (value - now[key]) * by;
    };
    toward('stop', goal);
    toward('work', live ? live.work : stop === DECIDE && approved ? 1 : WORK[stop]);
    const landed = (live ? live.started : stop) ? 1 : 0;
    toward('unit', landed);
    toward('x', pointer.x);
    toward('y', pointer.y);
    for (const id of TRADES) toward(id, lit.includes(id) ? 1 : 0);
    const before = now.drop;
    toward('drop', landed, 1 - Math.exp(-dt * 1.6));
    if (Math.abs(now.drop - before) > 1e-5) renderer.shadowMap.needsUpdate = true;
  }

  const from = new THREE.Vector3();
  const to = new THREE.Vector3();
  function draw() {
    const i = Math.max(0, Math.min(CAMERA.length - 2, Math.floor(now.stop)));
    const part = THREE.MathUtils.smoothstep(now.stop - i, 0, 1);
    from.lerpVectors(CAMERA[i][0], CAMERA[i + 1][0], part);
    to.lerpVectors(CAMERA[i][1], CAMERA[i + 1][1], part);
    const turn = now.x * 0.09 + Math.sin(time * 0.1) * 0.025;
    camera.position.set(
      from.x * Math.cos(turn) - from.z * Math.sin(turn),
      from.y + now.y * 3,
      from.x * Math.sin(turn) + from.z * Math.cos(turn),
    );
    camera.lookAt(to);
    camera.updateMatrixWorld();

    const up = 1 - now.drop;
    unit.position.y = H + 0.02 + up * (6.2 + Math.sin(time * 0.7) * 0.25);
    unit.rotation.y = up * (0.16 + Math.sin(time * 0.4) * 0.05);

    for (const id of TRADES) {
      paint[id].emissiveIntensity = now[id] * (id === 'mechanical' ? 0.55 : id === 'structural' ? 0.4 : 1.15);
    }
    paint.newUnit.emissiveIntensity = now.unit * 0.35;
    paint.lamp.emissiveIntensity = 0.4 + now.work * 5;
    for (const light of lights) light.intensity = now.work * light.userData.power;
    composer.render();
  }

  // The things labels point at. The unit moves, the rest stands still.
  const spots = {
    contractor: () => [5.9, 1.9, 14.6],
    mechanical: () => [unit.position.x + 2.6, unit.position.y + 2.7, unit.position.z + 1.5],
    electrical: () => [-13.8, 11.2, 11],
    structural: () => [21.5, H - 0.4, D / 2],
    'fire-protection': () => [1.8, H - 4.8, 11],
    architectural: () => [-6, 6.6, 11],
    plumbing: () => [9.4, 6.2, 11],
    // The suppliers are not on the site, so they stand off it.
    'air-unit-supplier': () => [27, 1.2, 15],
    'switchgear-supplier': () => [-15, 1.2, 14],
  };
  const at = new THREE.Vector3();

  resize();
  return {
    resize,
    goTo(stop) {
      goal = stop;
    },
    /** Lights the building from a job that is running, instead of from the story. */
    show(job) {
      live = job;
    },
    approve(yes) {
      approved = yes;
    },
    point(x, y) {
      pointer.x = x;
      pointer.y = y;
    },
    /** One frame, ``dt`` seconds after the last one. */
    frame(dt) {
      time += dt;
      advance(dt);
      draw();
    },
    /** Straight to the end of every movement, for people who asked for less of it. */
    jump() {
      advance(1e3);
      draw();
    },
    /** Draws fewer pixels. Returns false when there is nothing left to give up. */
    lighten() {
      if (ratio <= 0.75) return false;
      ratio = Math.max(0.75, ratio * 0.75);
      resize();
      return true;
    },
    /** Where a thing is on the canvas, in CSS pixels. */
    spot(id) {
      at.set(...spots[id]()).project(camera);
      return [(at.x * 0.5 + 0.5) * canvas.clientWidth, (0.5 - at.y * 0.5) * canvas.clientHeight];
    },
    dispose() {
      scene.traverse((o) => {
        o.geometry?.dispose();
        for (const m of [o.material].flat()) m?.dispose();
        if (o.isInstancedMesh) o.dispose();
        o.shadow?.dispose();
      });
      reflected.dispose();
      composer.passes.forEach((pass) => pass.dispose());
      composer.dispose();
      renderer.dispose();
    },
  };
}
