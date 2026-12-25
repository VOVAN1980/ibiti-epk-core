// The story of EPK in 3D: a safe, the owner's AI agent, a thief, the EPK guard, a watch drone and the owner.
// This file is the stage: figures that walk, speak and react, and props. What happens and what is said stands in story-play.js.
import * as THREE from "three";
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";
import { RoundedBoxGeometry } from "three/addons/geometries/RoundedBoxGeometry.js";
import { EffectComposer } from "three/addons/postprocessing/EffectComposer.js";
import { RenderPass } from "three/addons/postprocessing/RenderPass.js";
import { UnrealBloomPass } from "three/addons/postprocessing/UnrealBloomPass.js";
import { OutputPass } from "three/addons/postprocessing/OutputPass.js";

const COLORS = { calm: 0x3fe0ff, no: 0xff3b5c, yes: 0x35e69a, greedy: 0xffb23f, sad: 0x7aa2ff };
const PI = Math.PI;
const V = (x, y, z) => new THREE.Vector3(x, y, z);
const clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x));
const mix = (a, b, k) => a + (b - a) * k;
const ease = (t) => (t < 0.5 ? 4 * t * t * t : 1 - (-2 * t + 2) ** 3 / 2);

export function createStage(canvas, labels, { calm = false } = {}) {
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: false, alpha: false, powerPreference: "high-performance" });
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.05;
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  const scene = new THREE.Scene();
  scene.environment = new THREE.PMREMGenerator(renderer).fromScene(new RoomEnvironment(), 0.04).texture;
  const camera = new THREE.PerspectiveCamera(28, 1, 0.1, 140);
  const world = new THREE.Group();
  scene.add(world);

  // ------------------------------------------------------------------ helpers

  const picture = (w, h, draw) => {
    const c = Object.assign(document.createElement("canvas"), { width: w, height: h });
    draw(c.getContext("2d"), w, h);
    const t = new THREE.CanvasTexture(c);
    t.colorSpace = THREE.SRGBColorSpace;
    t.anisotropy = 4;
    return t;
  };
  const skin = (color, more = {}) => new THREE.MeshPhysicalMaterial({ color, roughness: 0.34, metalness: 0, clearcoat: 0.7, clearcoatRoughness: 0.22, ...more });
  const metal = (color, more = {}) => new THREE.MeshPhysicalMaterial({ color, roughness: 0.32, metalness: 0.92, envMapIntensity: 1.25, ...more });
  const light = (color) => new THREE.MeshBasicMaterial({ color: new THREE.Color(color).multiplyScalar(1.9), toneMapped: false });
  const put = (parent, geometry, material, x = 0, y = 0, z = 0) => {
    const m = new THREE.Mesh(geometry, material);
    m.position.set(x, y, z);
    m.castShadow = m.receiveShadow = !material.isMeshBasicMaterial;
    parent.add(m);
    return m;
  };
  const group = (parent, x = 0, y = 0, z = 0) => {
    const g = new THREE.Group();
    g.position.set(x, y, z);
    parent.add(g);
    return g;
  };
  const ball = (r) => new THREE.SphereGeometry(r, 36, 24), rod = (r, l) => new THREE.CapsuleGeometry(r, l, 8, 18), box = (w, h, d, r = 0.05) => new RoundedBoxGeometry(w, h, d, 3, r);
  const tube = (a, b, h, n = 36) => new THREE.CylinderGeometry(a, b, h, n);
  const white = skin(0xc9d3e6, { roughness: 0.26, clearcoat: 1, envMapIntensity: 0.8 }), black = skin(0x0a0d15, { roughness: 0.4 }), glass = skin(0x03050a, { roughness: 0.05, clearcoat: 1 });
  const gold = metal(0xf3cf78, { roughness: 0.22 }), chrome = metal(0xe6ecf7, { roughness: 0.18 });

  // ------------------------------------------------------------------ the room

  scene.background = picture(512, 512, (c) => {
    c.fillStyle = "#04060d";
    c.fillRect(0, 0, 512, 512);
    c.globalCompositeOperation = "lighter";
    for (const [cx, cy, size, rgb, a] of [[0.52, 0.42, 0.7, "40,84,190", 0.6], [1, 0, 0.6, "110,70,220", 0.34], [0, 0.1, 0.45, "30,110,190", 0.2]]) {
      const g = c.createRadialGradient(cx * 512, cy * 512, 0, cx * 512, cy * 512, size * 512);
      for (const [stop, k] of [[0, 1], [0.35, 0.55], [0.7, 0.15], [1, 0]]) g.addColorStop(stop, `rgba(${rgb},${a * k})`);
      c.fillStyle = g;
      c.fillRect(0, 0, 512, 512);
    }
  });
  const key = new THREE.DirectionalLight(0xfff1dc, 2.2);
  key.position.set(3.5, 9, 8);
  key.castShadow = true;
  key.shadow.mapSize.set(1024, 1024);
  Object.assign(key.shadow.camera, { left: -8, right: 8, top: 6, bottom: -4, near: 1, far: 26 });
  key.shadow.bias = -0.0006;
  key.shadow.normalBias = 0.03;
  const rimBlue = new THREE.DirectionalLight(0x4f8dff, 3.2), rimViolet = new THREE.DirectionalLight(0xa06bff, 2.2);
  rimBlue.position.set(-7, 4, -6);
  rimViolet.position.set(7, 5, -7);
  const alarm = new THREE.PointLight(0xff2244, 0, 16, 1.2);
  alarm.position.set(1.6, 4.6, 2.5);
  scene.add(key, rimBlue, rimViolet, alarm, new THREE.HemisphereLight(0x9fbfff, 0x0a0f1f, 0.35));
  const fade = picture(256, 256, (c) => { const g = c.createRadialGradient(128, 128, 0, 128, 128, 128); g.addColorStop(0, "#fff"); g.addColorStop(0.45, "#aaa"); g.addColorStop(1, "#000"); c.fillStyle = g; c.fillRect(0, 0, 256, 256); });
  const ground = put(world, new THREE.CircleGeometry(16, 64), new THREE.MeshStandardMaterial({ color: 0x0d1630, roughness: 0.4, metalness: 0.5, envMapIntensity: 0.35, transparent: true, alphaMap: fade }));
  ground.rotation.x = -PI / 2;
  ground.castShadow = false;
  const net = new THREE.Mesh(new THREE.PlaneGeometry(44, 44), new THREE.ShaderMaterial({
    transparent: true, depthWrite: false,
    uniforms: { t: { value: 0 }, pulse: { value: -9 }, tint: { value: new THREE.Color(COLORS.calm) }, from: { value: new THREE.Vector2(0, 0) } },
    vertexShader: "varying vec2 p; void main(){ p = position.xy; gl_Position = projectionMatrix * modelViewMatrix * vec4(position,1.); }",
    fragmentShader: `varying vec2 p; uniform float t; uniform float pulse; uniform vec3 tint; uniform vec2 from;
      float hexd(vec2 q){ q = abs(q); return max(dot(q, normalize(vec2(1.,1.7320508))), q.x); }
      void main(){
        vec2 q = p * 1.25; vec2 r = vec2(1.,1.7320508), h = r*.5;
        vec2 a = mod(q,r)-h, b = mod(q-h,r)-h; vec2 g = dot(a,a)<dot(b,b)?a:b;
        float e = smoothstep(.462,.5,hexd(g)), d = length(p), w = length(p - from);
        float ring = exp(-pow((w - (t-pulse)*7.)/.6,2.)) * exp(-(t-pulse)*1.2);
        vec3 c = mix(vec3(.12,.26,.56), tint, clamp(ring*1.5,0.,1.));
        gl_FragColor = vec4(c, e*exp(-d*d/60.)*(.26 + ring*1.3) + ring*.12);
      }`,
  }));
  net.rotation.x = -PI / 2;
  net.position.y = 0.006;
  world.add(net);

  // ------------------------------------------------------------------ figures: every one has a place, a direction, poses and a mood

  const actors = {};
  /** `poses` are numbers from 0 to 1 that the drawing below turns into gestures; they glide to their goals. */
  function actor(name, draw, { height, speed = 2.2, legs = [], arms = [], hover = false }) {
    const g = group(world);
    g.visible = false;
    const a = { name, g, height, speed, legs, arms, hover, x: 0, tx: 0, z: 0, face: 0, look: 0, stride: 0, phase: 0, pose: {}, goal: {}, eye: null, tone: new THREE.Color(COLORS.calm), jump: -9, shiver: -9 };
    actors[name] = a;
    draw(g, a);
    return a;
  }
  const limb = (parent, x, y, draw) => { const g = group(parent, x, y, 0); draw(g); return g; };

  /** Flat hand, fingers up. */
  function hand(parent, material, y) {
    const g = group(parent, 0, y, 0);
    put(g, box(0.27, 0.28, 0.1, 0.045), material);
    [-0.096, -0.032, 0.032, 0.096].forEach((fx, i) => put(g, rod(0.031, 0.13), material, fx, 0.22 + (i % 3 ? 0.02 : 0), 0));
    put(g, rod(0.034, 0.1), material, 0.165, 0.03, 0).rotation.z = -0.8;
    return g;
  }

  // the AI agent
  const agentHeadParts = (head, a, eyeMat) => {
    put(head, ball(0.52), white).scale.set(1.18, 0.9, 0.96);
    put(head, ball(0.47), glass, 0, -0.01, 0.13).scale.set(1.13, 0.7, 0.9);
    const eyes = [-0.2, 0.2].map((x) => put(head, rod(0.066, 0.085), eyeMat, x, 0, 0.525));
    put(head, rod(0.02, 0.2), chrome, 0, 0.56, 0);
    put(head, ball(0.075), eyeMat, 0, 0.74, 0);
    for (const s of [-1, 1]) put(head, tube(0.14, 0.14, 0.09, 28), black, s * 0.61, 0, 0).rotation.z = PI / 2;
    return eyes;
  };
  const badge = picture(256, 160, () => {});
  const badgeMat = new THREE.MeshBasicMaterial({ alphaMap: badge, transparent: true, toneMapped: false, depthWrite: false });
  actor("agent", (g, a) => {
    a.eye = light(COLORS.calm);
    a.head = group(g, 0, 2, 0);
    a.eyes = agentHeadParts(a.head, a, a.eye);
    put(g, ball(0.6), white, 0, 1, 0).scale.set(1, 1.12, 0.88);
    put(g, tube(0.2, 0.24, 0.2, 28), black, 0, 1.6, 0);
    put(g, new THREE.CylinderGeometry(0.575, 0.575, 0.36, 28, 1, true, -0.42, 0.84), glass, 0, 1.12, 0).scale.z = 0.94;
    put(g, new THREE.PlaneGeometry(0.46, 0.2875), badgeMat, 0, 1.12, 0.562);
    a.arms = [-1, 1].map((s) => limb(g, s * 0.62, 1.32, (arm) => {
      put(arm, ball(0.15), black);
      put(arm, rod(0.105, 0.42), white, 0, -0.34, 0);
      put(arm, ball(0.15), black, 0, -0.66, 0);
    }));
  }, { height: 2.95, speed: 2.6, hover: true });
  function setBadge(text) {
    const c = badge.image.getContext("2d");
    c.fillStyle = "#000";
    c.fillRect(0, 0, 256, 160);
    c.fillStyle = "#fff";
    c.font = "800 132px Outfit, \"Outfit Cyrillic\", Arial, sans-serif";
    c.textAlign = "center";
    c.textBaseline = "middle";
    c.fillText(text, 128, 86);
    badge.needsUpdate = true;
  }
  setBadge("AI");

  // people: the thief and the owner
  function person(g, a, { shirt, trousers, face, hair }) {
    put(g, rod(0.46, 0.5), shirt, 0, 1.12, 0).scale.z = 0.82;
    a.legs = [-1, 1].map((s) => limb(g, s * 0.2, 0.66, (leg) => {
      put(leg, rod(0.15, 0.32), trousers, 0, -0.29, 0);
      put(leg, box(0.28, 0.16, 0.42, 0.07), black, 0, -0.57, 0.07);
    }));
    a.head = group(g, 0, 2.03, 0);
    put(a.head, ball(0.42), face);
    a.eyes = [-0.15, 0.15].map((x) => {
      const e = group(a.head, x, 0.055, 0.385);
      put(e, ball(0.082), skin(0xffffff));
      put(e, ball(0.042), black, 0.01, -0.005, 0.066);
      return e;
    });
    a.mouth = put(a.head, new THREE.TorusGeometry(0.12, 0.02, 10, 24, PI), skin(0x7a2f1d), 0, -0.13, 0.375);
    hair(a.head);
    a.arms = [-1, 1].map((s) => limb(g, s * 0.47, 1.45, (arm) => {
      put(arm, rod(0.105, 0.4), a.sleeve ?? shirt, 0, -0.27, 0);
      put(arm, ball(0.12), face, 0, -0.6, 0);
    }));
  }
  const stripes = picture(16, 256, (c, w, h) => { for (let i = 0; i < 8; i++) { c.fillStyle = i % 2 ? "#14161d" : "#b9bec9"; c.fillRect(0, (i * h) / 8, w, h / 8 + 1); } });
  const cloth = skin(0x12141b, { roughness: 0.7, clearcoat: 0.1 }), pale = skin(0xf2bd9c, { clearcoat: 0.2, roughness: 0.6 });
  const thief = actor("thief", (g, a) => {
    a.sleeve = cloth;
    person(g, a, { shirt: skin(0xffffff, { map: stripes, roughness: 0.7, clearcoat: 0.1 }), trousers: cloth, face: pale, hair(head) {
      put(head, new THREE.SphereGeometry(0.45, 40, 20, 0, 2 * PI, 0, 1.12), cloth, 0, 0.02, 0);
      put(head, new THREE.TorusGeometry(0.4, 0.055, 12, 48), cloth, 0, 0.2, 0).rotation.x = PI / 2;
      put(head, new THREE.SphereGeometry(0.437, 40, 12, 0, 2 * PI, 1.3, 0.42), black);
    } });
    // a loot sack over the shoulder
    const sack = a.sack = group(g, -0.5, 0.86, -0.42), cord = skin(0x5b3c17, { roughness: 0.9, clearcoat: 0 });
    sack.rotation.set(0.25, 0, 0.35);
    const print = picture(512, 256, (c, w, h) => { c.fillStyle = "#c39a5f"; c.fillRect(0, 0, w, h); c.fillStyle = "rgba(92,62,24,.2)"; for (let x = 0; x < w; x += 6) c.fillRect(x, 0, 2, h); for (let y = 0; y < h; y += 6) c.fillRect(0, y, w, 2); c.fillStyle = "#2f1f0a"; c.font = "800 128px Outfit, \"Outfit Cyrillic\", Arial, sans-serif"; c.textAlign = "center"; c.textBaseline = "middle"; c.fillText("$", w / 2, 168); });
    const outline = [[0, 0], [0.24, 0.01], [0.35, 0.12], [0.39, 0.28], [0.36, 0.46], [0.26, 0.62], [0.13, 0.76], [0.08, 0.82], [0.12, 0.9], [0.18, 0.98]].map(([r, y]) => new THREE.Vector2(r, y));
    const burlap = skin(0xffffff, { map: print, roughness: 0.95, clearcoat: 0, side: THREE.DoubleSide });
    put(sack, new THREE.LatheGeometry(new THREE.SplineCurve(outline).getPoints(36), 40, PI), burlap);
    put(sack, new THREE.TorusGeometry(0.095, 0.026, 10, 28), cord, 0, 0.82, 0).rotation.x = PI / 2;
    // the agent's head as a disguise
    a.mask = group(world);
    a.maskEye = light(COLORS.calm);
    agentHeadParts(a.mask, a, a.maskEye);
    a.mask.scale.setScalar(1.06);
    // the owner's stolen key
    a.key = group(a.arms[1], 0, -0.72, 0.1);
    put(a.key, new THREE.TorusGeometry(0.2, 0.055, 14, 40), gold);
    put(a.key, rod(0.05, 0.62), gold, 0, -0.55, 0);
    for (const y of [-0.72, -0.88]) put(a.key, box(0.2, 0.08, 0.07, 0.02), gold, 0.12, y, 0);
    a.key.scale.setScalar(1.15);
  }, { height: 2.62, speed: 2.4 });
  actor("owner", (g, a) => {
    a.sleeve = skin(0x1f8f74, { roughness: 0.6, clearcoat: 0.2 });
    person(g, a, { shirt: a.sleeve, trousers: skin(0x2b3350, { roughness: 0.7, clearcoat: 0.1 }), face: skin(0xe9b08c, { clearcoat: 0.2, roughness: 0.6 }), hair(head) {
      const h = skin(0x4a2c18, { roughness: 0.8, clearcoat: 0.15 });
      put(head, new THREE.SphereGeometry(0.455, 40, 20, 0, 2 * PI, 0, 1.15), h, 0, 0.03, -0.03);
      put(head, ball(0.16), h, 0.14, 0.4, 0.2).scale.set(1.5, 0.7, 0.9);
    } });
    a.phone = put(a.arms[1], box(0.2, 0.36, 0.035, 0.015), black, 0, -0.7, 0.12);
    put(a.phone, new THREE.PlaneGeometry(0.17, 0.32), light(COLORS.yes), 0, 0, -0.02).rotation.y = PI;
  }, { height: 2.6, speed: 2.1 });

  // the guard, in uniform, with EPK across the chest
  const guard = actor("guard", (g, a) => {
    const uniform = skin(0x23418f, { roughness: 0.5, clearcoat: 0.35 }), trousers = skin(0x16244f, { roughness: 0.6, clearcoat: 0.2 });
    a.eye = light(COLORS.calm);
    a.legs = [-1, 1].map((s) => limb(g, s * 0.24, 0.86, (leg) => {
      put(leg, rod(0.19, 0.42), trousers, 0, -0.41, 0);
      put(leg, box(0.34, 0.2, 0.52, 0.08), black, 0, -0.75, 0.08);
    }));
    put(g, rod(0.56, 0.6), uniform, 0, 1.38, 0).scale.set(1.04, 1, 0.8);
    put(g, tube(0.6, 0.59, 0.13, 48), black, 0, 0.98, 0).scale.z = 0.8;
    put(g, box(0.2, 0.14, 0.05, 0.02), gold, 0, 0.98, 0.475);
    const name = picture(512, 192, (c) => { c.fillStyle = "#000"; c.fillRect(0, 0, 512, 192); c.fillStyle = "#fff"; c.font = "800 176px Outfit, \"Outfit Cyrillic\", Arial, sans-serif"; c.textAlign = "center"; c.textBaseline = "middle"; c.fillText("EPK", 256, 104); });
    put(g, new THREE.CylinderGeometry(0.582, 0.582, 0.3, 32, 1, true, -0.68, 1.36), new THREE.MeshBasicMaterial({ color: 0xf4f7ff, alphaMap: name, transparent: true, depthWrite: false }), 0, 1.4, 0).scale.set(1.04, 1, 0.8);
    const star = new THREE.Shape();
    for (let i = 0; i < 10; i++) { const t = PI / 2 + (i * PI) / 5, r = i % 2 ? 0.062 : 0.14; star[i ? "lineTo" : "moveTo"](Math.cos(t) * r, Math.sin(t) * r); }
    star.closePath();
    const starGeo = new THREE.ExtrudeGeometry(star, { depth: 0.03, bevelEnabled: true, bevelSize: 0.012, bevelThickness: 0.012, bevelSegments: 2 });
    put(g, starGeo, gold, 0.28, 1.72, 0.37).rotation.y = 0.35;
    for (const s of [-1, 1]) put(g, box(0.3, 0.07, 0.3, 0.03), gold, s * 0.47, 1.9, 0).rotation.z = -s * 0.5;
    put(g, tube(0.2, 0.24, 0.18, 28), black, 0, 2.04, 0);
    a.head = group(g, 0, 2.44, 0);
    put(a.head, ball(0.47), white).scale.set(1.08, 0.92, 0.96);
    put(a.head, ball(0.42), glass, 0, -0.03, 0.12).scale.set(1.12, 0.66, 0.9);
    a.eyes = [-0.17, 0.17].map((x) => put(a.head, rod(0.056, 0.07), a.eye, x, -0.02, 0.475));
    const cap = group(a.head, 0, 0.33, -0.02);
    cap.rotation.x = -0.1;
    put(cap, tube(0.47, 0.47, 0.15, 48), black);
    put(cap, tube(0.68, 0.48, 0.2, 48), uniform, 0, 0.17, 0);
    put(cap, new THREE.SphereGeometry(0.68, 48, 12, 0, 2 * PI, 0, PI / 2), uniform, 0, 0.27, 0).scale.y = 0.13;
    put(cap, new THREE.TorusGeometry(0.475, 0.018, 10, 60), gold, 0, 0.075, 0).rotation.x = PI / 2;
    const peak = put(cap, new THREE.CylinderGeometry(0.5, 0.54, 0.045, 48, 1, false, -PI / 2, PI), glass, 0, -0.06, 0.14);
    peak.scale.z = 1.12;
    peak.rotation.x = 0.2;
    put(cap, starGeo, gold, 0, 0.19, 0.57).rotation.x = -0.35;
    a.arms = [-1, 1].map((s) => limb(g, s * 0.63, 1.8, (arm) => {
      put(arm, ball(0.2), uniform);
      put(arm, rod(0.14, 0.5), uniform, 0, -0.38, 0);
      put(arm, tube(0.155, 0.155, 0.08, 28), gold, 0, -0.7, 0);
      arm.palm = hand(arm, white, -0.86);
    }));
  }, { height: 3.32, speed: 2.4 });

  // the watch drone
  const drone = actor("drone", (g, a) => {
    a.eye = light(COLORS.calm);
    put(g, ball(0.34), white).scale.set(1.15, 0.86, 1);
    put(g, ball(0.25), glass, 0, -0.02, 0.17);
    a.eyes = [put(g, ball(0.11), a.eye, 0, -0.02, 0.36)];
    a.rotors = [-1, 1].map((s) => {
      put(g, rod(0.035, 0.3), chrome, s * 0.5, 0.12, 0).rotation.z = PI / 2;
      put(g, tube(0.06, 0.06, 0.16, 20), black, s * 0.74, 0.18, 0);
      return put(g, new THREE.BoxGeometry(0.72, 0.015, 0.07), chrome, s * 0.74, 0.28, 0);
    });
    a.siren = put(g, new THREE.SphereGeometry(0.1, 20, 12, 0, 2 * PI, 0, PI / 2), light(COLORS.no), 0, 0.28, 0);
  }, { height: 0.42, speed: 4.5, hover: true });
  const beam = put(world, new THREE.CylinderGeometry(0.05, 0.62, 1, 28, 1, true), new THREE.MeshBasicMaterial({ color: 0xff4d6a, transparent: true, opacity: 0, blending: THREE.AdditiveBlending, depthWrite: false, side: THREE.DoubleSide, toneMapped: false }));

  // ------------------------------------------------------------------ the safe with the money, and the spare one

  const safe = group(world), cash = group(safe);
  const steel = metal(0x6d7d99, { roughness: 0.42 }), dark = metal(0x39455c, { roughness: 0.46 }), W = 2.5, H = 2.55, D = 1.7, T = 0.24;
  const wall = (w, h, d, x, y, z) => put(safe, new RoundedBoxGeometry(w, h, d, 4, 0.07), dark, x, y, z);
  wall(W, H, 0.16, 0, 0.16 + H / 2, -D / 2 + 0.08);
  for (const s of [-1, 1]) {
    wall(T, H, D, s * (W / 2 - T / 2), 0.16 + H / 2, 0);
    wall(W, T, D, 0, 0.16 + (s > 0 ? H - T / 2 : T / 2), 0);
    for (const z of [-0.6, 0.6]) put(safe, tube(0.13, 0.16, 0.18, 24), black, s, 0.08, z);
  }
  put(safe, new THREE.BoxGeometry(W - 2 * T, 0.05, D - 0.4), steel, 0, 1.5, -0.1);
  const notes = skin(0x3fae6b, { roughness: 0.75, clearcoat: 0 }), band = skin(0xf4f1e4, { roughness: 0.8, clearcoat: 0 });
  const bundle = (parent, x, y, z) => { const g = group(parent, x, y, z); put(g, box(0.48, 0.11, 0.62, 0.02), notes); put(g, new THREE.BoxGeometry(0.12, 0.113, 0.625), band); return g; };
  const stock = []; // everything of value inside, in the order it leaves
  for (const [x, y, n] of [[-0.6, 0.4, 5], [-0.05, 0.4, 4], [-0.62, 1.53, 3]]) for (let i = 0; i < n; i++) stock.push(bundle(cash, x + Math.sin(i * 7) * 0.02, y + 0.06 + i * 0.12, 0.1));
  const ingot = tube(0.1, 0.15, 0.5, 4);
  ingot.rotateY(PI / 4);
  ingot.scale(1.5, 0.28, 1);
  for (const [x, y] of [[0.52, 0.47], [0.8, 0.47], [0.66, 0.62], [0.1, 1.6], [0.42, 1.6], [0.26, 1.75], [0.72, 1.6]]) { const m = put(cash, ingot, gold, x, y, 0.12); m.rotation.y = PI / 2; stock.push(m); }
  stock.sort((a, b) => b.position.y - a.position.y);
  const inside = new THREE.PointLight(0xffd58a, 0, 5, 1.6);
  inside.position.set(-0.2, 1.75, 0.3);
  safe.add(inside);
  const door = group(safe, W / 2 - T - 0.01, 0.16 + H / 2, D / 2 - 0.02), dw = W - 2 * T + 0.02, dh = H - 2 * T + 0.02, leaf = group(door, -dw / 2, 0, 0);
  put(leaf, new RoundedBoxGeometry(dw, dh, 0.22, 4, 0.06), steel);
  put(leaf, new RoundedBoxGeometry(dw - 0.3, dh - 0.3, 0.06, 4, 0.025), metal(0x8a9bb8, { roughness: 0.36 }), 0, 0, 0.12);
  for (const sx of [-1, 1]) for (const sy of [-1, 1]) put(leaf, tube(0.05, 0.05, 0.05, 20), chrome, sx * (dw / 2 - 0.085), sy * (dh / 2 - 0.085), 0.12).rotation.x = PI / 2;
  for (const y of [-0.62, 0.62]) put(door, rod(0.075, 0.24), chrome, 0.05, y, 0.1);
  const handwheel = (parent, x, y, z, k = 1) => {
    const w = group(parent, x, y, z);
    put(w, new THREE.TorusGeometry(0.42, 0.052, 16, 64), chrome);
    put(w, tube(0.13, 0.15, 0.16), gold).rotation.x = PI / 2;
    for (let i = 0; i < 5; i++) {
      const t = (i * 2 * PI) / 5 + PI / 2;
      put(w, rod(0.032, 0.46), chrome, Math.cos(t) * 0.27, Math.sin(t) * 0.27, 0).rotation.z = t - PI / 2;
      put(w, ball(0.075), gold, Math.cos(t) * 0.56, Math.sin(t) * 0.56, 0);
    }
    w.scale.setScalar(k);
    return w;
  };
  const wheel = handwheel(leaf, 0, -0.27, 0.3);
  put(leaf, tube(0.07, 0.09, 0.14, 24), chrome, 0, -0.27, 0.18).rotation.x = PI / 2;
  const screen = (parent, w, x, y, z) => {
    const t = picture(512, 160, () => {});
    put(parent, box(w * 1.09, w * 0.36, 0.06, 0.025), black, x, y, z - 0.034);
    put(parent, new THREE.PlaneGeometry(w, w * 0.3125), new THREE.MeshBasicMaterial({ map: t, toneMapped: false }), x, y, z);
    let shown = null;
    return (text) => {
      if (text === shown) return;
      shown = text;
      const c = t.image.getContext("2d");
      c.fillStyle = "#03150f";
      c.fillRect(0, 0, 512, 160);
      c.fillStyle = "#4dffb4";
      c.font = "bold 108px 'JetBrains Mono', Consolas, monospace";
      c.textAlign = "center";
      c.textBaseline = "middle";
      c.fillText(text, 256, 86);
      t.needsUpdate = true;
    };
  };
  const show = screen(leaf, 1.3, 0, 0.66, 0.184);

  const spare = group(world), coat = metal(0x2f7fe0, { roughness: 0.38 });
  spare.visible = false;
  put(spare, new RoundedBoxGeometry(1.25, 1.25, 1, 4, 0.12), coat, 0, 0.82, 0);
  put(spare, new RoundedBoxGeometry(1.02, 1.02, 0.08, 4, 0.035), metal(0x67aaf5, { roughness: 0.34 }), 0, 0.82, 0.5);
  handwheel(spare, 0, 0.68, 0.62, 0.55);
  const showSpare = screen(spare, 0.8, 0, 1.17, 0.575);
  const spareWheels = [-1, 1].flatMap((s) => [-0.32, 0.32].map((z) => { const m = put(spare, tube(0.17, 0.17, 0.1, 24), black, s * 0.48, 0.17, z); m.rotation.z = PI / 2; m.rotation.y = PI / 2; return m; }));
  const lid = group(spare, 0, 1.45, -0.45);
  put(lid, new RoundedBoxGeometry(1.2, 0.09, 0.95, 3, 0.04), coat, 0, 0.03, 0.45);

  // ------------------------------------------------------------------ the request on paper, the money in the air, scraps

  const slip = group(world), paper = new THREE.MeshPhysicalMaterial({ color: 0xa9b3c6, roughness: 0.9, side: THREE.DoubleSide });
  const teeth = [-0.42, -0.25, -0.08, 0.09, 0.26, 0.42], zig = (i) => (i % 2 ? -0.09 : -0.02);
  const halves = [0.56, -0.56].map((y) => {
    const s = new THREE.Shape();
    s.moveTo(-0.42, y);
    s.lineTo(0.42, y);
    for (let i = teeth.length - 1; i >= 0; i--) s.lineTo(teeth[i], zig(i));
    s.closePath();
    const g = group(slip);
    put(g, new THREE.ShapeGeometry(s), paper);
    return g;
  });
  const ink = new THREE.MeshBasicMaterial({ color: 0x33405e });
  put(halves[0], new THREE.BoxGeometry(0.62, 0.075, 0.012), ink, 0, 0.4, 0.012);
  put(halves[0], new THREE.BoxGeometry(0.62, 0.075, 0.012), ink, 0, 0.24, 0.012);
  put(halves[0], new THREE.BoxGeometry(0.4, 0.075, 0.012), ink, -0.11, 0.08, 0.012);
  const stamp = new THREE.MeshBasicMaterial({ color: COLORS.yes, transparent: true, opacity: 0 });
  put(halves[1], new THREE.RingGeometry(0.13, 0.17, 32), stamp, 0.14, -0.34, 0.014);
  put(halves[1], new THREE.BoxGeometry(0.05, 0.13, 0.005), stamp, 0.105, -0.355, 0.016).rotation.z = 0.7;
  put(halves[1], new THREE.BoxGeometry(0.05, 0.2, 0.005), stamp, 0.17, -0.33, 0.016).rotation.z = -0.6;
  const scrawl = group(halves[1]); // the false signature
  [[-0.3, -0.4, 0.5], [-0.22, -0.4, -0.5], [-0.14, -0.4, 0.45], [-0.06, -0.4, -0.45], [0.02, -0.4, 0.6]].forEach(([x, y, r]) => { put(scrawl, new THREE.BoxGeometry(0.03, 0.17, 0.005), new THREE.MeshBasicMaterial({ color: 0xc81e3c }), x, y, 0.014).rotation.z = r; });
  scrawl.visible = false;
  slip.visible = false;
  const paperState = { at: "none", from: null, t: -99, rip: -99, k: 0 };

  const flyers = Array.from({ length: 18 }, () => { const b = bundle(world, 0, 0, 0); b.visible = false; b.trip = null; return b; });
  const BITS = 240, bitPos = new Float32Array(BITS * 3).fill(-99), bitCol = new Float32Array(BITS * 3), bitGeo = new THREE.BufferGeometry();
  bitGeo.setAttribute("position", new THREE.BufferAttribute(bitPos, 3));
  bitGeo.setAttribute("color", new THREE.BufferAttribute(bitCol, 3));
  const bits = new THREE.Points(bitGeo, new THREE.PointsMaterial({ size: 0.075, vertexColors: true, transparent: true, depthWrite: false }));
  bits.frustumCulled = false;
  world.add(bits);
  const flying = [];
  let spareBit = 0;
  function burst(at, color, n = 60, speed = 2.6) {
    if (calm) return;
    for (let i = 0; i < n; i++) {
      const v = V(Math.random() - 0.6, Math.random() * 0.9, Math.random() - 0.35).normalize().multiplyScalar(speed * (0.3 + Math.random()));
      flying.push({ i: spareBit, p: at.clone().add(V((Math.random() - 0.5) * 0.7, (Math.random() - 0.5) * 0.9, 0)), v, age: 0, life: 0.9 + Math.random() * 0.9, c: new THREE.Color(Math.random() < 0.5 ? 0xffffff : color) });
      spareBit = (spareBit + 1) % BITS;
    }
  }

  // ------------------------------------------------------------------ size, camera, labels

  let width = 1, height = 1, wide = true, sharp = 1.75, unit = 60;
  const composer = new EffectComposer(renderer, new THREE.WebGLRenderTarget(4, 4, { type: THREE.HalfFloatType, samples: 4 }));
  composer.addPass(new RenderPass(scene, camera));
  const bloom = new UnrealBloomPass(new THREE.Vector2(256, 256), 0.3, 0.45, 1.05);
  composer.addPass(bloom);
  composer.addPass(new OutputPass());
  const flatten = Math.tan(THREE.MathUtils.degToRad(camera.fov / 2)) * 2;
  /** Named places; everything on stage is told where to go by name. */
  const spots = {};
  const cam = { x: 0, y: 2, zoom: 1, gx: 0, gy: 2, gz: 1, shake: 0 };

  function resize() {
    const { clientWidth: w, clientHeight: h } = canvas.parentElement; // not the box on screen: the window grows while it opens
    if (!w || !h) return;
    width = w;
    height = h;
    const dpr = Math.min(window.devicePixelRatio || 1, sharp);
    renderer.setPixelRatio(dpr);
    composer.setPixelRatio(dpr);
    renderer.setSize(width, height, false);
    composer.setSize(width, height);
    const before = wide;
    wide = width > 700;
    if (before !== wide) flipped = true;
    const across = wide ? 11.6 : 7.4, tall = wide ? 5.7 : 7.9;
    unit = Math.min(height / tall, width / across);
    const half = width / unit / 2;
    Object.assign(spots, wide
      ? { out: -half - 1.6, away: half + 1.6, whisper: -4.3, asks: -2.55, close: -2.0, guard: -0.05, board: 1.35, safe: 3.55, case: -1.95, owner: -3.35, drone: -4.9, droneY: 3.75, boardX: 3.7, boardY: 3.02 }
      : { out: -half - 1.4, away: half + 1.4, whisper: -3.0, asks: -1.95, close: -1.45, guard: 0.1, board: 0.75, safe: 2.3, case: -1.0, owner: -2.45, drone: -2.3, droneY: 5.65, boardX: 1.35, boardY: 5.2 });
    base.y = wide ? 2.05 : 3.0;
    base.dist = height / unit / flatten;
    camera.aspect = width / height;
    camera.updateProjectionMatrix();
    safe.position.set(spots.safe, 0, -0.35);
    guard.x = guard.tx = spots.guard;
    drone.g.scale.setScalar(wide ? 1 : 0.8);
    if (calm) frameOnce();
  }
  const base = { y: 2, dist: 14 };
  let flipped = false;
  const spot = V(0, 0, 0);
  const onScreen = (x, y, z) => { world.localToWorld(spot.set(x, y, z)).project(camera); return [((spot.x + 1) / 2) * width, ((1 - spot.y) / 2) * height]; };
  const place = (el, x, y, up) => { el.style.transform = `translate(-50%, ${up ? -100 : 0}%) translate(${x.toFixed(1)}px, ${y.toFixed(1)}px)`; };
  function placeLabels() {
    const names = [];
    for (const [who, a] of Object.entries(actors)) {
      const el = labels.names[who];
      const [x, y] = who === "drone" ? onScreen(a.x, a.y - 0.42, 0.4) : onScreen(a.x, 0, 0.9);
      const seen = a.g.visible && x > 12 && x < width - 12;
      el.style.opacity = seen ? 1 : 0;
      if (who === "drone") place(el, clamp(x, el.offsetWidth / 2 + 4, width - el.offsetWidth / 2 - 4), y, false); else if (seen) names.push({ el, x, y: onScreen(0, 0, 0.9)[1] + 6, w: el.offsetWidth });
    }
    const [sx] = onScreen(spots.safe, 0, 0.5);
    names.push({ el: labels.names.safe, x: sx, y: onScreen(0, 0, 0.9)[1] + 6, w: labels.names.safe.offsetWidth });
    labels.names.safe.style.opacity = 1;
    const [cx] = onScreen(spare.position.x, 0, 0.9), caseSeen = spare.visible && cx > 12 && cx < width - 12;
    labels.names.spare.style.opacity = caseSeen ? 1 : 0;
    if (caseSeen) names.push({ el: labels.names.spare, x: cx, y: onScreen(0, 0, 0.9)[1] + 6, w: labels.names.spare.offsetWidth });
    names.sort((a, b) => a.x - b.x);
    let edge = 4;
    let below = 0; // a phone is too narrow for all the names in one line: what does not fit goes to a second one
    for (const n of names) {
      n.x = clamp(n.x, n.w / 2 + 4, width - n.w / 2 - 4);
      if (!wide && n.x - n.w / 2 < edge && below <= edge) { n.x = Math.max(n.x, below + n.w / 2); below = n.x + n.w / 2 + 9; n.y += 18; }
      else { n.x = Math.max(n.x, edge + n.w / 2); edge = n.x + n.w / 2 + 9; }
      place(n.el, n.x, n.y, false);
    }

    const [bx, by] = onScreen(spots.boardX, spots.boardY, -0.3), bw = labels.board.offsetWidth, boardAt = clamp(bx, bw / 2 + 6, width - bw / 2 - 6), boardLow = Math.max(by, labels.board.offsetHeight + 6);
    const free = labels.board.classList.contains("on") ? boardAt - bw / 2 - 10 : width - 6; // where the board begins
    const talk = [];
    for (const [who, el] of Object.entries(labels.says)) {
      if (!el.classList.contains("on")) continue;
      if (who === "drone") { // the watch speaks from above: its words hang under its name
        const [x, y] = onScreen(drone.x, drone.y - 0.42, 0.4), w = el.offsetWidth, at = clamp(x, w / 2 + 6, width - w / 2 - 6);
        place(el, at, Math.max(y + labels.names.drone.offsetHeight + 14, at + w / 2 > free ? boardLow + 12 : 0), false);
        el.style.setProperty("--tail", `${clamp(x - at, 18 - w / 2, w / 2 - 18).toFixed(0)}px`);
        continue;
      }
      const a = actors[who], [x, y] = onScreen(a.x, a.y + (!wide && who === "thief" ? 3.1 : a.height), 0.2), w = el.offsetWidth;
      const lean = who === "thief" && a.x < guard.x ? w * 0.26 : 0; // keeps clear of the guard
      talk.push({ el, who, h: el.offsetHeight, head: x, x: clamp(x - lean, w / 2 + 6, (x < free && y - el.offsetHeight < boardLow && free > w + 12 ? free : width - 6) - w / 2), y: Math.max(y, el.offsetHeight + 6), w });
    }
    talk.sort((a, b) => a.head - b.head);
    for (let i = 1; i < talk.length; i++) { // bubbles never cover each other
      const l = talk[i - 1], r = talk[i], over = l.x + l.w / 2 + 10 - (r.x - r.w / 2);
      if (over > 0) { r.x = Math.min(r.x + over, Math.max(r.x, (free > r.w + 12 ? free : width - 6) - r.w / 2)); l.x = Math.max(l.w / 2 + 6, Math.min(l.x, r.x - r.w / 2 - 10 - l.w / 2)); }
    }
    const [l, r] = talk, tight = r && r.x - r.w / 2 < l.x + l.w / 2 + 2 && l.y - l.h < r.y + 8 && r.y - r.h < l.y + 8; // no room for two: the guard is heard
    for (const b of talk) { b.el.style.visibility = tight && b.who !== "guard" ? "hidden" : ""; place(b.el, b.x, b.y, true); b.el.style.setProperty("--tail", `${clamp(b.head - b.x, 18 - b.w / 2, b.w / 2 - 18).toFixed(0)}px`); }
    place(labels.board, boardAt, boardLow, true);
  }

  // ------------------------------------------------------------------ what the play may ask for

  const props = { door: 0, lid: 0, stamp: 0, alarm: 0, beam: 0 }, want = { ...props };
  let now = 0, sum = 0, sumGoal = 0, sumSpare = 0, maskOff = -99, maskOn = false, keyOn = false, keyDrop = -99, spareGoal = 0;
  const maskFrom = V(0, 0, 0);
  const money = (n) => `${Math.round(n).toLocaleString("en").replace(/,/g, " ")} $`;

  const api = {
    spots,
    point: V,
    get wide() { return wide; },
    get now() { return now; },
    actors,
    /** Everybody off, the safe shut and full: the start of a chapter. */
    reset(amount) {
      for (const a of Object.values(actors)) { a.g.visible = false; a.pose = {}; a.goal = {}; a.x = a.tx = spots.out; a.look = 0; a.face = 0; a.z = 0; a.stride = 0; a.jump = a.shiver = -9; a.tone.set(COLORS.calm); a.run = 1; }
      Object.assign(guard, { x: spots.guard, tx: spots.guard, look: -0.5, face: -0.5 });
      guard.g.visible = true;
      Object.assign(want, { door: 0, lid: 0, stamp: 0, alarm: 0, beam: 0 });
      Object.assign(props, want);
      paperState.at = "none";
      paperState.rip = -99;
      flyers.forEach((f) => { f.trip = null; f.visible = false; });
      stock.forEach((m) => { m.visible = true; delete m.leaveAt; });
      flying.length = 0;
      bitPos.fill(-99);
      sum = sumGoal = amount;
      sumSpare = 0;
      maskOn = keyOn = scrawl.visible = false;
      thief.sack.visible = true;
      maskOff = keyDrop = -99;
      spare.visible = false;
      Object.assign(cam, { gx: 0, gy: 0, gz: 1, x: 0, y: 0, zoom: 1, shake: 0 });
    },
    enter(who, x, look = 0) { const a = actors[who]; a.g.visible = true; a.x = a.tx = x; a.look = a.face = look; },
    leave(who) { actors[who].g.visible = false; },
    /** Resolves nothing: the play waits as long as the way takes, see `way`. */
    go(who, x, run = 1) { const a = actors[who]; a.tx = x; a.run = run; if (calm) a.x = x; },
    way: (who) => { const a = actors[who]; return Math.abs(a.tx - a.x) / (a.speed * a.run); },
    /** In front of the others, so that somebody can walk past them. */
    front(who, z) { actors[who].z = z; },
    look(who, angle) { actors[who].look = angle; },
    pose(who, goals) { Object.assign(actors[who].goal, goals); },
    mood(who, name) { actors[who].tone.set(COLORS[name]); },
    jump(who) { actors[who].jump = now; },
    shiver(who) { actors[who].shiver = now; },
    camera(x, y, zoom) { Object.assign(cam, { gx: x, gy: y, gz: zoom }); },
    shake() { cam.shake = calm ? 0 : 1; },
    door(open) { want.door = open ? 1 : 0; },
    alarm(on) { want.alarm = on ? 1 : 0; },
    beam(on) { want.beam = on ? 1 : 0; },
    /** The request on paper: "hand" of somebody → "desk" in front of the guard → "gone". */
    slip(at, who) { Object.assign(paperState, { from: slip.position.clone(), prev: paperState.at, at, who, t: now }); if (at === "hand") { paperState.rip = -99; want.stamp = props.stamp = 0; } },
    stamp() { want.stamp = 1; },
    tear() { if (calm) { slip.position.set(spots.guard - 1.12, 1.78, 1.25); slip.scale.setScalar(1); } paperState.at = "torn"; paperState.rip = now; burst(slip.position, COLORS.no); },
    pulse(color) { net.material.uniforms.pulse.value = now; net.material.uniforms.tint.value.set(COLORS[color]); net.material.uniforms.from.value.set(spots.guard, -0.3); },
    mask(on) { maskOn = on; if (on) maskOff = -99; },
    unmask() { maskFrom.set(thief.x, 2.05, 0.3); maskOff = now; maskOn = false; },
    sack(on) { thief.sack.visible = on; },
    scrawl(on) { scrawl.visible = on; },
    key(on) { keyOn = on; keyDrop = -99; },
    /** `n` bundles fly from the safe to a point; the display counts along. */
    pay(n, amount, to) {
      sumGoal = sum - amount;
      for (let i = 0; i < n; i++) { const f = flyers.find((x) => !x.trip); if (f) f.trip = { t: now + i * 0.13, from: V(spots.safe - 0.35 + (i % 3) * 0.2, 1.3, 0.6), to: to.clone(), high: 1.5 + (i % 4) * 0.22 }; }
    },
    empty() { let i = 0; for (const m of stock) { m.leaveAt = now + i++ * 0.11; } },
    spareIn(x) { spare.visible = true; spareGoal = x; if (spare.position.x < spots.out - 0.1 || calm) spare.position.x = calm ? x : spots.out; },
    spareFrom(x) { spare.position.set(x, 0, 0.55); spareGoal = x; },
    lid(open) { want.lid = open ? 1 : 0; },
    fillSpare(amount) { api.spareAmount = amount; },
    spareAmount: 0,
    setBadge,
    frame: () => frameOnce(),
    labels: () => placeLabels(),
    onTick: () => {},
    onFlip: () => {},
  };

  // ------------------------------------------------------------------ every frame

  const pointer = { x: 0, y: 0, sx: 0, sy: 0 };
  window.addEventListener("pointermove", (e) => { pointer.x = (e.clientX / window.innerWidth) * 2 - 1; pointer.y = (e.clientY / window.innerHeight) * 2 - 1; }, { passive: true });
  const a1 = V(0, 0, 0), a2 = V(0, 0, 0), bright = new THREE.Color();
  const glide = (from, to, speed, dt) => from + (to - from) * (calm ? 1 : 1 - Math.exp(-dt * speed));

  function moveActor(a, dt) {
    const dx = a.tx - a.x, step = a.speed * a.run * dt, walking = Math.abs(dx) > 0.02;
    a.x = Math.abs(dx) <= step ? a.tx : a.x + Math.sign(dx) * step;
    a.stride = glide(a.stride, walking ? 1 : 0, 9, dt);
    if (walking) a.phase += step * (a.hover ? 2 : 5.2);
    a.face = glide(a.face, walking ? Math.sign(dx) * 1.2 : a.look, 9, dt);
    for (const k of Object.keys(a.goal)) a.pose[k] = glide(a.pose[k] ?? 0, a.goal[k], k === "stop" || k === "grab" ? 13 : 7, dt);
    const p = (k) => a.pose[k] ?? 0;
    const hop = clamp((now - a.jump) / 0.55), shake = Math.exp(-(now - a.shiver) * 2.2) * Math.sin(now * 38) * 0.05;
    const crouch = p("sneak");
    a.y = (a.hover ? 0.1 + Math.sin(now * 1.8) * 0.05 : Math.abs(Math.sin(a.phase)) * 0.06 * a.stride) + Math.sin(hop * PI) * 0.5 - crouch * 0.12;
    a.g.position.set(a.x + shake, a.y, a.z);
    a.g.rotation.set((a.hover ? 0 : 0.1 * a.stride) + crouch * 0.2 - p("proud") * 0.08, a.face, a.hover ? 0 : Math.sin(a.phase) * 0.04 * a.stride);
    a.legs.forEach((leg, i) => { leg.rotation.x = Math.sin(a.phase + i * PI) * (0.35 + 0.35 * Math.min(1.4, a.run)) * a.stride - crouch * 0.15; });
    const blink = Math.sin(now * 0.9 + a.height * 7) > 0.985 ? 0.12 : 1;
    a.eyes.forEach((e) => { e.scale.y = blink * (1 - p("frown") * 0.45 + p("shock") * 0.55); });
    if (a.eye) a.eye.color.lerp(bright.copy(a.tone).multiplyScalar(1.9), calm ? 1 : 1 - Math.exp(-dt * 9));
    if (a.mouth) { const down = Math.max(p("shock"), p("sad")); a.mouth.rotation.z = PI; a.mouth.scale.set(1, mix(1, -1, down) || 0.01, 1); a.mouth.position.y = mix(-0.13, -0.22, down); }
    if (a.head) a.head.rotation.set(p("droop") * 0.45 + p("read") * (0.16 + Math.sin(now * 6) * 0.05) - p("proud") * 0.12, p("deny") * Math.sin(now * 9) * 0.32 + p("glance") * 0.8 + p("spy") * Math.sin(now * 3.2) * 0.55, Math.sin(now * 1.3 + a.height) * 0.03);
    return p;
  }

  function update(dt) {
    now += dt;
    api.onTick(dt);
    const t = now;
    for (const k of Object.keys(props)) props[k] = glide(props[k], want[k], k === "door" ? 4 : 6, dt);

    // camera: leans towards what matters and with the pointer
    cam.x = glide(cam.x, cam.gx * (wide ? 1 : 0.25), 2.4, dt);
    cam.y = glide(cam.y, cam.gy * (wide ? 1 : 0.3), 2.4, dt);
    cam.zoom = glide(cam.zoom, wide ? cam.gz : 1, 2.4, dt);
    pointer.sx = glide(pointer.sx, pointer.x, 2.5, dt);
    pointer.sy = glide(pointer.sy, pointer.y, 2.5, dt);
    cam.shake = Math.max(0, cam.shake - dt * 2.8);
    const j = cam.shake * cam.shake * 0.08;
    camera.position.set(cam.x + pointer.sx * 0.9 + Math.sin(t * 0.2) * 0.2 + (Math.random() - 0.5) * j, base.y + cam.y + 0.75 - pointer.sy * 0.4 + (Math.random() - 0.5) * j, base.dist / cam.zoom);
    const low = base.y + cam.y - (wide ? 2.85 * (1 - 1 / cam.zoom) : 0); // closer, but the feet stay in the picture
    camera.position.y += low - base.y - cam.y;
    camera.lookAt(cam.x, low, 0);
    camera.updateMatrixWorld();

    // agent
    let a = actors.agent, p = moveActor(a, dt);
    badgeMat.color.copy(a.eye.color);
    a.g.rotation.z = -Math.sign(a.tx - a.x) * 0.12 * a.stride * Math.cos(a.face);
    a.arms.forEach((arm, i) => { arm.rotation.set(Math.sin(t * 1.7 + i) * 0.07 - p("offer") * 1.25 - p("cheer") * 2.7, 0, (i ? 1 : -1) * (0.16 + p("cheer") * 0.25)); });

    // thief
    a = thief; p = moveActor(a, dt);
    const swing = (i) => Math.sin(a.phase + i * PI + PI) * 0.6 * a.stride;
    a.arms[0].rotation.set(swing(0) * 0.4 - p("rub") * (1.05 + Math.sin(t * 13) * 0.08) - p("shock") * 2.5 - 0.35, 0, -0.18 - p("shock") * 0.35 + p("rub") * 0.42);
    a.arms[1].rotation.set(swing(1) - p("whisper") * (1.75 + Math.sin(t * 7) * 0.1) - p("rub") * (1.05 + Math.cos(t * 13) * 0.08) - p("shock") * 2.5 - p("offer") * 1.3 - p("show") * 2.6, 0, 0.18 + p("shock") * 0.35 - p("rub") * 0.42 - p("whisper") * 0.15);
    a.key.visible = keyOn;
    a.key.rotation.set(PI - p("show") * 0.2, t * 0.0 + Math.sin(t * 3) * 0.3, 0);
    a.mask.visible = a.g.visible && (maskOn || t - maskOff < 4);
    if (maskOn) {
      a.head.getWorldPosition(a1);
      a.mask.position.set(a1.x, a1.y + 0.02, a1.z + 0.02);
      a.mask.rotation.set(a.head.rotation.x, a.face + a.head.rotation.y, Math.sin(t * 2.4) * 0.07);
    } else if (a.mask.visible) { // knocked off: flies, bounces, stays on the floor
      const s = t - maskOff, fall = 0.93, y = s < fall ? 2.05 + 1.6 * s - 4.2 * s * s : 0.45 + Math.abs(Math.sin((s - fall) * 6)) * 0.45 * Math.exp(-(s - fall) * 2.6);
      a.mask.position.set(maskFrom.x - 1.0 * Math.min(s, 1.5), Math.max(0.45, y), maskFrom.z + 0.9 * Math.min(s, 1.1));
      a.mask.rotation.set(0, 0.2, Math.min(s, 1.5) * 4.4);
      a.maskEye.color.setScalar(Math.max(0.12, 1.4 - s * 1.6));
    }
    if (maskOn) a.maskEye.color.set(COLORS.calm).multiplyScalar(1.9);

    // owner
    a = actors.owner; p = moveActor(a, dt);
    a.arms[0].rotation.set(Math.sin(a.phase) * 0.6 * a.stride - p("wave") * 2.7, 0, -0.18 - p("wave") * (0.3 + Math.sin(t * 9) * 0.25));
    a.arms[1].rotation.set(-p("phone") * 1.45 - p("push") * 1.2, 0, 0.14 - p("phone") * 0.35);
    a.phone.visible = p("phone") > 0.3;

    // guard
    a = guard; p = moveActor(a, dt);
    a.arms.forEach((arm, i) => {
      const left = !i, up = left ? Math.max(p("stop"), p("grab")) : Math.max(p("point"), p("salute") * 1.35), sw = Math.sin(a.phase + i * PI) * 0.5 * a.stride;
      arm.rotation.set(mix(0.06, -1.5, up) + sw - (left ? 0 : p("board") * 2.35), 0, (left ? -1 : 1) * mix(0.15, left ? 0.05 : 0.7 - p("salute") * 0.55, up) + (left ? 0 : p("board") * 0.35));
      arm.palm.rotation.x = mix(PI, 1.5, clamp(up)) + (left ? 0 : p("board") * 0.1);
    });

    // drone
    a = drone; p = moveActor(a, dt);
    a.y = spots.droneY + Math.sin(t * 2.3) * 0.09;
    a.g.position.y = a.y;
    a.g.position.z = 0.55;
    a.g.rotation.z = clamp((a.x - a.tx) * 0.25, -0.35, 0.35);
    a.rotors.forEach((r, i) => { r.rotation.y = t * 38 * (i ? -1 : 1); });
    const blinkOn = Math.sin(t * 13) > 0;
    a.siren.visible = props.alarm > 0.3 && blinkOn;
    alarm.intensity = props.alarm * (blinkOn ? 46 : 8);
    alarm.color.set(Math.sin(t * 6.5) > 0 ? 0xff2244 : 0x3d6bff);
    a1.set(a.x, a.y - 0.05, 0.9);
    if (api.beamAt === "thief") a2.set(thief.x, 0.4, 0.2); else a2.set(spots.boardX - (wide ? 1.3 : 0), spots.boardY + 0.5, -0.3);
    beam.visible = a.g.visible && props.beam > 0.02;
    beam.position.lerpVectors(a1, a2, 0.5);
    beam.scale.set(1, a1.distanceTo(a2), 1);
    beam.quaternion.setFromUnitVectors(a.up ??= V(0, 1, 0), a1.clone().sub(a2).normalize());
    beam.material.opacity = props.beam * (0.24 + Math.sin(t * 20) * 0.05);

    // safes
    door.rotation.y = props.door * 1.5;
    wheel.rotation.z = props.door * 4.2;
    inside.intensity = props.door * 8;
    sum = Math.abs(sumGoal - sum) < 1 || calm ? sumGoal : glide(sum, sumGoal, 1.9, dt);
    show(money(sum));
    for (const m of stock) if (m.leaveAt !== undefined && (t >= m.leaveAt || calm)) { m.visible = false; delete m.leaveAt; }
    if (spare.visible) {
      const dx = spareGoal - spare.position.x, step = 2.1 * dt;
      spare.position.x = Math.abs(dx) < step || calm ? spareGoal : spare.position.x + Math.sign(dx) * step;
      spare.position.z = 0.55;
      spareWheels.forEach((w) => { w.rotation.x = -spare.position.x / 0.17; });
      lid.rotation.x = -props.lid * 1.35;
      sumSpare = Math.abs(api.spareAmount - sumSpare) < 1 || calm ? api.spareAmount : glide(sumSpare, api.spareAmount, 1.7, dt);
      showSpare(money(sumSpare));
    }

    // the request
    const s = paperState, since = calm ? 0.45 : t - s.rip, torn = s.at === "torn" && since < 1.6;
    slip.visible = s.at === "hand" || s.at === "desk" || torn || (s.at === "gone" && t - s.t < 0.5);
    paper.color.set(torn ? 0xe07f8c : 0xa9b3c6);
    if (s.at === "hand") { const h = actors[s.who]; a1.set(h.x + 0.95, h.y + 1.5, 0.95); slip.position.lerp(a1, s.prev === "hand" ? 1 : calm ? 1 : 1); slip.scale.setScalar(0.62 * Math.max(0.001, calm ? 1 : clamp((t - s.t) / 0.25))); }
    if (s.at === "desk") {
      const q = calm ? 1 : ease(clamp((t - s.t) / 0.6));
      a2.set(spots.guard - 1.12, 1.78, 1.25);
      slip.position.lerpVectors(s.from, a2, q);
      slip.position.y += Math.sin(q * PI) * 0.35 + Math.sin(t * 2.4) * 0.025;
      slip.scale.setScalar(mix(0.62, 1, q));
    }
    if (s.at === "gone") slip.scale.setScalar(Math.max(0.001, 1 - clamp((t - s.t) / 0.45)));
    if (torn) slip.scale.setScalar(Math.max(0.001, 1 - clamp((since - 1) / 0.6)));
    stamp.opacity = props.stamp;
    const tear = torn ? 1 - Math.exp(-since * 5) : 0, fall = torn ? since * since * 0.9 : 0;
    halves[0].position.set(-tear * 0.22, tear * 0.2 - fall * 0.7, 0);
    halves[0].rotation.z = tear * 0.42;
    halves[1].position.set(tear * 0.2, -tear * 0.18 - fall, 0);
    halves[1].rotation.z = -tear * 0.5;

    for (const f of flyers) {
      if (!f.trip) continue;
      const q = calm ? 1 : (t - f.trip.t) / 1.05;
      f.visible = q > 0 && q < 1;
      if (q >= 1) { f.trip = null; continue; }
      if (q <= 0) continue;
      f.position.lerpVectors(f.trip.from, f.trip.to, ease(q));
      f.position.y += Math.sin(q * PI) * f.trip.high;
      f.position.z += Math.sin(q * PI) * 0.7;
      f.rotation.set(q * 5, q * 4, q * 3);
      f.scale.setScalar(0.9);
    }
    for (let i = flying.length - 1; i >= 0; i--) {
      const f = flying[i], left = clamp(1 - (f.age += dt) / f.life);
      f.v.y -= dt * 4.2;
      f.v.multiplyScalar(1 - Math.min(0.9, dt * 1.1));
      f.p.addScaledVector(f.v, dt);
      if (f.p.y < 0.04) { f.p.y = 0.04; f.v.set(0, 0, 0); }
      bitPos.set(left ? [f.p.x, f.p.y, f.p.z] : [0, -99, 0], f.i * 3);
      bitCol.set([f.c.r * left, f.c.g * left, f.c.b * left], f.i * 3);
      if (!left) flying.splice(i, 1);
    }
    bitGeo.attributes.position.needsUpdate = bitGeo.attributes.color.needsUpdate = true;
    net.material.uniforms.t.value = t;
    placeLabels();
  }

  function frameOnce() { update(1 / 60); composer.render(); }
  let running = false, visible = true, paused = false, slow = 0, frames = 0, ticket = 0;
  const clock = new THREE.Clock();
  function loop() {
    if (!running) return;
    const dt = clock.getDelta();
    if (!paused) update(Math.min(dt, 0.1));
    composer.render();
    if (++frames > 30) slow = slow * 0.95 + (dt > 0.045 ? 0.05 : 0);
    if (slow > 0.6) lighten();
    ticket = requestAnimationFrame(loop);
  }
  /** On a slow machine the scene gives up what it can spare, one thing at a time. */
  function lighten() {
    slow = frames = 0;
    if (sharp > 1) sharp = 1;
    else if (composer.renderTarget1.samples) for (const target of [composer.renderTarget1, composer.renderTarget2]) { target.samples = 0; target.dispose(); }
    else if (key.castShadow) key.castShadow = false;
    else if (bloom.enabled) bloom.enabled = false;
    else if (sharp > 0.7) sharp = 0.7;
    else frames = -1e9;
    resize();
  }
  function wake() {
    const should = visible && !document.hidden && !calm;
    if (should && !running) { running = true; clock.getDelta(); ticket = requestAnimationFrame(loop); }
    if (!should) { running = false; cancelAnimationFrame(ticket); }
  }
  api.pause = (on) => { paused = on; };
  resize();
  flipped = false;
  api.reset(0);
  new IntersectionObserver(([e]) => { visible = e.isIntersecting; wake(); }).observe(canvas);
  document.addEventListener("visibilitychange", wake);
  new ResizeObserver(() => {
    resize();
    if (paused && !flipped) update(0); // a paused picture follows the new size too
    if (flipped) { flipped = false; api.onFlip(); }
  }).observe(canvas.parentElement);
  wake();
  return api;
}
