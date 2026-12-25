/**
 * The building and the site around it, made of nothing but boxes and rods so
 * that a few thousand parts draw as a few dozen. Lengths are in meters. The
 * first argument of `box` and `rod` names the material; a trade's name means
 * the part is that trade's work and lights up with it.
 */
import * as THREE from 'three';
/** Bays along the front and the side, and floors. */
const BX = 7.5, NX = 6, BZ = 7.5, NZ = 3, FH = 4.3, NF = 4;

export const W = BX * NX, D = BZ * NZ, H = FH * NF;

export function buildSite(mats) {
  const boxes = {}, cyls = {};
  const o = new THREE.Object3D();
  const box = (k, w, h, d, x, y, z, ry = 0, rz = 0, rx = 0) => {
    o.position.set(x, y, z);
    o.rotation.set(rx, ry, rz);
    o.scale.set(w, h, d);
    o.updateMatrix();
    (boxes[k] ??= []).push(o.matrix.clone());
  };
  const up = new THREE.Vector3(0, 1, 0), a = new THREE.Vector3(), b = new THREE.Vector3(), q = new THREE.Quaternion();
  const rod = (k, p, r2, r) => {
    a.set(...p);
    b.set(...r2);
    const v = b.clone().sub(a), l = v.length();
    q.setFromUnitVectors(up, v.normalize());
    const m = new THREE.Matrix4().compose(a.clone().add(b).multiplyScalar(0.5), q, new THREE.Vector3(r, l, r));
    (cyls[k] ??= []).push(m);
  };
  const X = i => -W / 2 + i * BX, Z = j => -D / 2 + j * BZ;

  // --- structure
  for (let f = 0; f <= NF; f++) {
    const y = f * FH;
    box('slab', W + 1.1, 0.22, D + 1.1, 0, y - 0.11, 0);
    box('slabEdge', W + 1.16, 0.09, D + 1.16, 0, y - 0.2, 0);
    if (f > 0) {
      for (let j = 0; j <= NZ; j++) for (let i = 0; i < NX; i++) {
        const x = X(i) + BX / 2;
        box('steel', BX - 0.3, 0.05, 0.26, x, y - 0.26, Z(j));
        box('steel', BX - 0.3, 0.36, 0.05, x, y - 0.46, Z(j));
        box('steel', BX - 0.3, 0.05, 0.26, x, y - 0.66, Z(j));
      }
      for (let i = 0; i <= NX; i++) for (let j = 0; j < NZ; j++) {
        const z = Z(j) + BZ / 2;
        box('steel', 0.22, 0.04, BZ - 0.3, X(i), y - 0.26, z);
        box('steel', 0.05, 0.32, BZ - 0.3, X(i), y - 0.44, z);
        box('steel', 0.22, 0.04, BZ - 0.3, X(i), y - 0.62, z);
      }
      for (let i = 0; i < NX; i++) for (let k = 1; k < 3; k++) for (let j = 0; j < NZ; j++) {
        box('steel', 0.09, 0.24, BZ - 0.3, X(i) + k * BX / 3, y - 0.36, Z(j) + BZ / 2);
      }
    }
  }
  for (let f = 0; f < NF; f++) for (let i = 0; i <= NX; i++) for (let j = 0; j <= NZ; j++) {
    const y = f * FH + FH / 2 - 0.1;
    box('steel', 0.34, FH - 0.2, 0.05, X(i), y, Z(j) - 0.15);
    box('steel', 0.34, FH - 0.2, 0.05, X(i), y, Z(j) + 0.15);
    box('steel', 0.05, FH - 0.2, 0.3, X(i), y, Z(j));
  }

  // core and stairs
  for (let f = 0; f < NF; f++) {
    const y = f * FH + FH / 2 - 0.1;
    box('concrete', 0.25, FH - 0.2, 5.4, X(2) + 0.8, y, Z(1) + 3.7);
    box('concrete', 0.25, FH - 0.2, 5.4, X(3) - 0.8, y, Z(1) + 3.7);
    box('concrete', 5.9, FH - 0.2, 0.25, X(2) + 3.75, y, Z(1) + 1);
    for (let s = 0; s < 12; s++) box('concrete', 1.3, 0.12, 0.32, X(2) + 2, f * FH + 0.18 + s * 0.175, Z(1) + 5.8 - s * 0.32);
    for (let s = 0; s < 12; s++) box('concrete', 1.3, 0.12, 0.32, X(2) + 3.8, f * FH + 2.3 + s * 0.165, Z(1) + 2.2 + s * 0.32);
  }

  // brace bay
  for (let f = 0; f < NF; f++) {
    const x = X(NX);
    rod('steel', [x, f * FH, Z(0)], [x, f * FH + FH - 0.6, Z(1)], 0.09);
    rod('steel', [x, f * FH, Z(1)], [x, f * FH + FH - 0.6, Z(0)], 0.09);
  }

  // partitions, back half
  for (let f = 0; f < NF - 1; f++) {
    for (let i = 0; i < NX; i++) {
      if ((i + f) % 3 === 2) continue;
      box('wall', 0.12, FH - 0.95, BZ - 1.2, X(i) + BX / 2, f * FH + (FH - 0.95) / 2, Z(0) + BZ / 2 - 0.2);
    }
    box('wall', W - 14, FH - 0.95, 0.12, -5, f * FH + (FH - 0.95) / 2, Z(1) - 0.6);
  }

  // facade: complete on the left, climbing to the right
  {
    const zf = D / 2 + 0.42;
    for (let f = 0; f < NF; f++) {
      const upto = [NX * 5, NX * 3.4, NX * 2, NX * 0.8][f];
      const n = NX * 5;
      const mw = W / n;
      for (let i = 0; i < upto; i++) {
        const x = -W / 2 + mw * (i + 0.5);
        box('glass', mw - 0.05, FH - 0.5, 0.03, x, f * FH + FH / 2 - 0.1, zf);
        box('mullion', 0.06, FH - 0.05, 0.13, x - mw / 2, f * FH + FH / 2 - 0.1, zf + 0.02);
        box('mullion', mw, 0.05, 0.1, x, f * FH + FH - 0.42, zf + 0.02);
        box('mullion', mw, 0.05, 0.1, x, f * FH + 0.92, zf + 0.02);
      }
      box('mullion', upto * mw, 0.42, 0.1, -W / 2 + upto * mw / 2, f * FH - 0.1, zf);
    }
    const xf = -W / 2 - 0.42;
    for (let f = 0; f < NF; f++) {
      const n = NZ * 5, mw = D / n;
      const up = [15, 15, 12, 6][f];
      for (let i = n - up; i < n; i++) {
        const z = -D / 2 + mw * (i + 0.5);
        box('glass', 0.03, FH - 0.5, mw - 0.05, xf, f * FH + FH / 2 - 0.1, z);
        box('mullion', 0.13, FH - 0.05, 0.06, xf - 0.02, f * FH + FH / 2 - 0.1, z - mw / 2);
        box('mullion', 0.1, 0.05, mw, xf - 0.02, f * FH + FH - 0.42, z);
        box('mullion', 0.1, 0.05, mw, xf - 0.02, f * FH + 0.92, z);
      }
      box('mullion', 0.1, 0.42, up * mw, xf, f * FH - 0.1, D / 2 - up * mw / 2);
    }
  }

  // --- mechanical
  for (let f = 0; f < NF; f++) {
    const y = (f + 1) * FH - 1.08;
    box('mechanical', W - 6, 0.6, 1.15, -0.5, y, Z(2) + 1.6);
    for (let s = 0; s < 13; s++) box('mechanical', 0.07, 0.68, 1.23, -W / 2 + 4 + s * 3, y, Z(2) + 1.6);
    for (let i = 0; i < NX; i++) for (const sd of [-1, 1]) {
      const x = X(i) + BX / 2 + sd * 1.1;
      const z0 = Z(2) + 1.6, z1 = sd > 0 ? Z(3) - 1.6 : Z(1) + 0.6;
      box('mechanical', 0.55, 0.4, Math.abs(z1 - z0), x, y + 0.02, (z0 + z1) / 2);
      rod('mechanical', [x, y, z1], [x, y - 0.42, z1], 0.2);
      box('mechanical', 0.85, 0.09, 0.85, x, y - 0.45, z1);
      for (let s = 1; s < 4; s++) box('mechanical', 0.61, 0.46, 0.05, x, y + 0.02, z0 + (z1 - z0) * s / 4);
    }
    rod('mechanical', [X(4) + 2, f * FH, Z(1) + 1.4], [X(4) + 2, (f + 1) * FH, Z(1) + 1.4], 0.55);
  }
  box('mechanical', 1.3, 1.5, 1.2, X(4) + 2, H + 0.75, Z(1) + 1.4);

  // --- electrical
  for (let f = 0; f < NF; f++) {
    const y = (f + 1) * FH - 0.86;
    const z = Z(1) + 0.9;
    box('electrical', W - 4, 0.03, 0.5, 0, y, z);
    box('electrical', W - 4, 0.13, 0.03, 0, y + 0.05, z - 0.25);
    box('electrical', W - 4, 0.13, 0.03, 0, y + 0.05, z + 0.25);
    for (let c = 0; c < 4; c++) rod('electrical', [-W / 2 + 2, y + 0.06, z - 0.17 + c * 0.11], [W / 2 - 2, y + 0.06, z - 0.17 + c * 0.11], 0.035);
    for (let i = 0; i < NX; i++) for (let j = 0; j < NZ; j++) {
      const x = X(i) + BX / 2;
      for (const dx of [-2, 1.9]) {
        box('lamp', 0.16, 0.07, 3.1, x + dx, (f + 1) * FH - 1.62, Z(j) + BZ / 2);
        rod('steel', [x + dx, (f + 1) * FH - 1.6, Z(j) + BZ / 2 - 1], [x + dx, (f + 1) * FH - 0.3, Z(j) + BZ / 2 - 1], 0.012);
        rod('steel', [x + dx, (f + 1) * FH - 1.6, Z(j) + BZ / 2 + 1], [x + dx, (f + 1) * FH - 0.3, Z(j) + BZ / 2 + 1], 0.012);
      }
    }
    box('electrical', 0.5, 1.9, 0.22, X(1) + 0.9, f * FH + 1.4, Z(1) - 0.4);
    box('electrical', 0.5, 1.9, 0.22, X(1) + 1.6, f * FH + 1.4, Z(1) - 0.4);
  }
  rod('electrical', [X(1) + 1.2, 0, Z(1) - 0.2], [X(1) + 1.2, H + 0.4, Z(1) - 0.2], 0.09);
  rod('electrical', [X(1) + 1.2, H + 0.4, Z(1) - 0.2], [X(3) + 3.4, H + 0.4, Z(1) - 0.2], 0.09);
  rod('electrical', [X(3) + 3.4, H + 0.4, Z(1) - 0.2], [X(3) + 3.4, H + 0.4, Z(1) + 3], 0.09);

  // --- fire protection
  for (let f = 0; f < NF; f++) {
    const y = (f + 1) * FH - 0.76;
    const z = Z(2) + 3.9;
    rod('fire-protection', [-W / 2 + 1, y, z], [W / 2 - 1, y, z], 0.085);
    for (let i = 0; i < NX * 2; i++) {
      const x = -W / 2 + 2 + i * BX / 2;
      rod('fire-protection', [x, y, Z(1) + 1.8], [x, y, Z(3) - 0.9], 0.045);
      for (let h = 0; h < 4; h++) {
        const zz = Z(1) + 2.4 + h * 3.3;
        rod('fire-protection', [x, y, zz], [x, y - 0.62, zz], 0.03);
        rod('fire-protection', [x, y - 0.62, zz], [x, y - 0.66, zz], 0.11);
      }
    }
  }
  rod('fire-protection', [-W / 2 + 1, 0, Z(2) + 3.9], [-W / 2 + 1, H - 0.76, Z(2) + 3.9], 0.11);

  // --- plumbing
  for (const dx of [0, 0.5, 0.95]) {
    rod('plumbing', [X(3) + 1.2 + dx, 0, Z(1) + 1.6], [X(3) + 1.2 + dx, H + (dx ? 0 : 1.1), Z(1) + 1.6], dx ? 0.06 : 0.11);
  }
  for (let f = 0; f < NF; f++) {
    const y = (f + 1) * FH - 1.3;
    rod('plumbing', [X(3) + 1.2, y, Z(1) + 1.6], [X(5) + 4, y - 0.12, Z(1) + 1.6], 0.085);
    for (let i = 0; i < 4; i++) rod('plumbing', [X(3) + 4 + i * 2.9, y - 0.05, Z(1) + 1.6], [X(3) + 4 + i * 2.9, y + 0.9, Z(1) + 1.6], 0.05);
  }

  // --- architectural: ceiling grid in the front bays, two floors
  for (const f of [0, 1]) {
    const y = (f + 1) * FH - 1.72;
    for (let i = 0; i <= 25; i++) box('architectural', 0.03, 0.045, BZ * 1 - 0.6, -W / 2 + 0.6 + i * 1.2, y, Z(0) + BZ / 2);
    for (let j = 0; j <= 5; j++) box('architectural', 30, 0.045, 0.03, -W / 2 + 15.6, y, Z(0) + 0.6 + j * 1.2);
  }

  // --- roof: parapet, old units, and the new one
  const p = 0.7;
  box('slab', W + 1.1, p, 0.18, 0, H + p / 2, -D / 2 - 0.45);
  box('slab', W + 1.1, p * 0.45, 0.18, 0, H + p * 0.22, D / 2 + 0.45);
  box('slab', 0.18, p, D + 1, -W / 2 - 0.45, H + p / 2, 0);
  box('slab', 0.18, p, D + 1, W / 2 + 0.45, H + p / 2, 0);
  const rtu = (k, x, y, z, w, h, d) => {
    box(k, w, h, d, x, y + h / 2 + 0.35, z);
    box(k + 'Dark', w * 0.96, 0.35, d * 0.94, x, y + 0.17, z);
    for (let i = 0; i < 9; i++) box(k + 'Dark', w * 0.4, 0.05, 0.04, x - w * 0.24, y + 0.7 + i * (h - 0.7) / 9, z + d / 2 + 0.01);
    box(k + 'Dark', 0.03, h * 0.8, 0.03, x + w * 0.05, y + h / 2 + 0.35, z + d / 2 + 0.02);
    box(k + 'Dark', 0.03, h * 0.8, 0.03, x + w * 0.28, y + h / 2 + 0.35, z + d / 2 + 0.02);
    const n = Math.max(2, Math.round(w / 2));
    for (let i = 0; i < n; i++) {
      const fx = x - w / 2 + w * (i + 0.5) / n;
      rod(k + 'Dark', [fx, y + h + 0.35, z], [fx, y + h + 0.62, z], d * 0.3);
      rod(k, [fx, y + h + 0.62, z], [fx, y + h + 0.66, z], d * 0.32);
    }
  };
  rtu('unit', X(1) + 2, H, Z(1) - 1, 5, 1.7, 2.6);
  rtu('unit', X(4) + 5.6, H, Z(0) + 3, 3.6, 1.5, 2.3);

  // --- people
  const person = (x, y, z, r) => {
    rod('person', [x - 0.1, y, z], [x - 0.08, y + 0.8, z], 0.085);
    rod('person', [x + 0.12 * Math.cos(r), y, z + 0.12], [x + 0.06, y + 0.8, z], 0.085);
    rod('vest', [x, y + 0.78, z], [x, y + 1.42, z], 0.2);
    rod('person', [x, y + 1.42, z], [x, y + 1.62, z], 0.11);
    rod('hat', [x, y + 1.62, z], [x, y + 1.74, z], 0.15);
  };
  [[-15, 0, 13.5], [-14.1, 0, 13.9], [6, 0, 14.6], [18, 0, 9], [13, FH * 2, 8.8], [14, FH * 2, 8.2], [2, FH * 2, 9.5], [19, FH, 9], [8, FH * 3, 8], [-3, FH * 3, 9.6], [12, H, 3], [4, H, 7.5], [10, H, 6.8], [20, FH * 3, 2]].forEach(([x, y, z], i) => person(x, y, z, i));

  // --- site
  {
    box('ground', 1400, 0.2, 1400, 0, -0.32, 0);
    for (let i = 0; i < 5; i++) box('steel', 9, 0.24, 0.24, 31, -0.1 + Math.floor(i / 3) * 0.26, 12 + i % 3 * 0.4);
    for (let i = 0; i < 6; i++) box('unitDark', 1.2, 0.12, 1.2, -29, 0 + i * 0.13, 15);
    box('slab', 6.1, 2.6, 2.44, -34, 1.1, 3);
    for (let i = 0; i < 14; i++) box('slabEdge', 0.04, 2.4, 0.03, -36.8 + i * 0.43, 1.1, 4.24);
    for (let i = 0; i < 8; i++) rod('unit', [27 + i % 4 * 0.62, 0.1 + Math.floor(i / 4) * 0.5, 2], [27 + i % 4 * 0.62, 0.1 + Math.floor(i / 4) * 0.5, 6.4], 0.28);
  }

  // --- crane
  const hook = new THREE.Vector3(X(4) - 1.2, H, Z(2) - 0.6);
  {
    const cx = W / 2 + 8, cz = -7, ch = H + 27;
    const s = 0.85;
    for (const [dx, dz] of [[-1, -1], [1, -1], [1, 1], [-1, 1]]) rod('crane', [cx + dx * s, 0, cz + dz * s], [cx + dx * s, ch, cz + dz * s], 0.07);
    for (let y = 0; y < ch - 1.6; y += 1.7) {
      const c = [[-s, -s], [s, -s], [s, s], [-s, s]];
      for (let i = 0; i < 4; i++) {
        const A = c[i], B = c[(i + 1) % 4];
        rod('crane', [cx + A[0], y, cz + A[1]], [cx + B[0], y + 1.7, cz + B[1]], 0.035);
        rod('crane', [cx + A[0], y, cz + A[1]], [cx + B[0], y, cz + B[1]], 0.035);
      }
    }
    const dir = new THREE.Vector3(hook.x - cx, 0, hook.z - cz).normalize(), sd = new THREE.Vector3(-dir.z, 0, dir.x);
    const P = (t, s2, y) => [cx + dir.x * t + sd.x * s2, ch + y, cz + dir.z * t + sd.z * s2];
    const L = 46;
    rod('crane', P(-13, 0.6, 0.3), P(L, 0.6, 0.3), 0.07);
    rod('crane', P(-13, -0.6, 0.3), P(L, -0.6, 0.3), 0.07);
    rod('crane', P(0, 0, 1.7), P(L, 0, 1.4), 0.07);
    for (let t = 0; t < L - 1; t += 1.5) {
      rod('crane', P(t, 0.6, 0.3), P(t + 0.75, 0, 1.6), 0.03);
      rod('crane', P(t, -0.6, 0.3), P(t + 0.75, 0, 1.6), 0.03);
      rod('crane', P(t + 1.5, 0.6, 0.3), P(t + 0.75, 0, 1.6), 0.03);
      rod('crane', P(t + 1.5, -0.6, 0.3), P(t + 0.75, 0, 1.6), 0.03);
      rod('crane', P(t, 0.6, 0.3), P(t + 1.5, -0.6, 0.3), 0.025);
    }
    rod('crane', P(0, 0, 0), P(0, 0, 7), 0.16);
    rod('crane', P(0, 0, 7), P(L * 0.62, 0, 1.5), 0.035);
    rod('crane', P(0, 0, 7), P(-12, 0, 0.4), 0.035);
    box('concrete', 2, 2.2, 1.5, ...P(-11.5, 0, -0.7), -Math.atan2(dir.z, dir.x));
    box('slab', 1.3, 1.7, 1.3, ...P(1, 1.5, -0.8), -Math.atan2(dir.z, dir.x));
    hook.y = ch;
  }
  const group = new THREE.Group();
  const ub = new THREE.BoxGeometry(1, 1, 1), uc = new THREE.CylinderGeometry(1, 1, 1, 14);
  for (const [set, geo] of [[boxes, ub], [cyls, uc]]) for (const k in set) {
    const m = mats[k] || mats.steel;
    const im = new THREE.InstancedMesh(geo, m, set[k].length);
    set[k].forEach((x, i) => im.setMatrixAt(i, x));
    im.castShadow = k !== 'glass' && k !== 'ground' && k !== 'lamp';
    im.receiveShadow = true;
    im.frustumCulled = false;
    group.add(im);
  }

  // the new unit, on the hook
  const unit = new THREE.Group();
  const add = (m, w, h, d, x, y, z) => {
    const e = new THREE.Mesh(ub, m);
    e.scale.set(w, h, d);
    e.position.set(x, y, z);
    e.castShadow = e.receiveShadow = true;
    unit.add(e);
  };
  const cyl = (m, r, h, x, y, z) => {
    const e = new THREE.Mesh(uc, m);
    e.scale.set(r, h, r);
    e.position.set(x, y, z);
    e.castShadow = true;
    unit.add(e);
  };
  const N = mats.newUnit, K = mats.newUnitDark;
  add(N, 7.4, 2.3, 3.1, 0, 1.5, 0);
  add(K, 7.2, 0.35, 2.9, 0, 0.17, 0);
  for (let i = 0; i < 12; i++) add(K, 2.6, 0.06, 0.05, -2, 0.85 + i * 0.13, 1.57);
  for (let i = 0; i < 4; i++) add(K, 0.04, 2, 0.04, 0.2 + i * 1.05, 1.5, 1.57);
  for (let i = 0; i < 3; i++) {
    cyl(K, 0.95, 0.32, -2.4 + i * 2.4, 2.8, 0);
    cyl(N, 1.02, 0.06, -2.4 + i * 2.4, 2.96, 0);
  }
  const wire = new THREE.Group();
  const w = (x1, y1, z1, x2, y2, z2) => {
    const A = new THREE.Vector3(x1, y1, z1), B = new THREE.Vector3(x2, y2, z2), v = B.clone().sub(A);
    const e = new THREE.Mesh(uc, mats.crane);
    e.scale.set(0.03, v.length(), 0.03);
    e.position.copy(A).add(B).multiplyScalar(0.5);
    e.quaternion.setFromUnitVectors(up, v.normalize());
    wire.add(e);
  };
  for (const [x, z] of [[-3.5, -1.4], [3.5, -1.4], [3.5, 1.4], [-3.5, 1.4]]) w(x, 2.65, z, 0, 6, 0);
  w(0, 6, 0, 0, 60, 0);
  unit.add(wire);
  unit.position.set(hook.x, H, hook.z);
  group.add(unit);
  return {
    group: group,
    unit: unit
  };
}
