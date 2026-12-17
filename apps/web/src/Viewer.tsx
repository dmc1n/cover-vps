import { Info, Icon, StatusChip } from "./icons";
import { disposeObject, trackRenderer } from "./dispose3d";
import { useEffect, useRef, useState, type MutableRefObject } from "react";
import { UnfoldView, type FrameHook } from "./Unfold";
import { MeasureTool, VentSizes } from "./Measure";
import * as THREE from "three";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { Drape, fileUrl, Rain } from "./api";
import { GlLost, pixelRatio, watchContext } from "./gl";
import { zipperGroup, type Zipper } from "./zippers3d";

// The 3D view: the furniture, the cover surface (water spots in red) and the panels, each a
// layer that can be switched on and off. The GLB files are in metres, Y up.

interface Layer {
  file: string;
  label: string;
  opacity: number;
}

const LAYERS: Layer[] = [
  { file: "model.glb", label: "Furniture", opacity: 1 },
  { file: "balloons.glb", label: "Balloons", opacity: 1 },
  { file: "chairs.glb", label: "Chair space", opacity: 0.35 },
  { file: "preview.glb", label: "Cover surface", opacity: 0.55 },
  { file: "panels.glb", label: "Panels", opacity: 1 },
];

// Rain drops: the paths are in mm, Z up (the engine's coordinates); the scene is glTF (metres,
// Y up): x, z, -y.
const toScene = (p: number[]) =>
  new THREE.Vector3(p[0] / 1000, p[2] / 1000, -p[1] / 1000);
const DROP_SPEED = 0.6; // path points per frame
const DROPS_SHOWN = 160;
const DRAPE_SPEED = 0.35; // frames of the fall per screen frame

// Air vents (vents.json, ADR-073): the opening drawn just outside the cover, with its hood.
interface Vent {
  piece: string;
  centre_mm: number[];
  corners_mm: number[][]; // bottom left, bottom right, top right, top left, from outside
  normal: number[];
  size_mm: number[];
  // vents.json format 3 (ADR-146): the hood's top stitch line, and the logo frame from
  // finished.json (the cutting file's own frame) where the sewn hood puts it
  hood?: { seam_mm: number[][]; down: number[]; length_mm: number };
  logo?: {
    corners_mm: number[][]; // bottom left, bottom right, top right, top left, from outside
    below_seam_mm: number[]; // its top and bottom edge under the hood's stitch line
    size_mm: number[];
  } | null;
}
// "placed": every vent has its logo; "missing": finished.json has none (export again);
// "none": the vents carry no logo; undefined: a vents.json from before format 3
type LogoState = "placed" | "missing" | "none" | undefined;
const VENT_LIFT_MM = 4; // the opening sits this far outside the cover, so it is never hidden
const HOOD_MM = 60; // how far the hood hint stands out at its lower edge
const VENTS_KEY = "viewer.vents";
const LOGO_KEY = "viewer.ventLogo"; // the vents' logo, on unless switched off (ADR-146)
const ventsSaved = () => {
  try {
    return localStorage.getItem(VENTS_KEY) === "1";
  } catch {
    return false;
  }
};
const logoSaved = () => {
  try {
    return localStorage.getItem(LOGO_KEY) !== "0";
  } catch {
    return true;
  }
};

// how far the hood stands out of the cover this far down from its stitch line (0 to 1 of its
// length): the same curve for the hood and the logo on it, so the logo lies on the hood
const hoodOut = (s: number) =>
  HOOD_MM * Math.sin((Math.min(Math.max(s, 0), 1) * Math.PI) / 2);

function logoTexture(): THREE.CanvasTexture {
  // the round logo (ADR-190) on a square quad: transparent outside the circle
  const c = document.createElement("canvas");
  c.width = 256;
  c.height = 256;
  const g = c.getContext("2d")!;
  g.fillStyle = "rgba(255,255,255,0.9)";
  g.beginPath();
  g.arc(128, 128, 124, 0, 2 * Math.PI);
  g.fill();
  g.strokeStyle = "#1d4fd8";
  g.lineWidth = 6;
  g.stroke();
  g.fillStyle = "#1d4fd8";
  g.font = "700 64px 'Work Sans Variable', system-ui, sans-serif";
  g.textAlign = "center";
  g.textBaseline = "middle";
  g.fillText("LOGO", 128, 134);
  return new THREE.CanvasTexture(c);
}

function ventGroup(vents: Vent[], withLogo: boolean): THREE.Group {
  const group = new THREE.Group();
  const opening = new THREE.MeshBasicMaterial({
    color: "#26241f",
    side: THREE.DoubleSide,
  });
  const hood = new THREE.MeshStandardMaterial({
    color: "#b89f74",
    side: THREE.DoubleSide,
    roughness: 0.8,
  });
  const frame = new THREE.LineBasicMaterial({ color: "#d4472e" });
  const seeThrough = new THREE.MeshStandardMaterial({
    color: "#b89f74",
    side: THREE.DoubleSide,
    roughness: 0.8,
    transparent: true,
    opacity: 0.55,
    depthWrite: false,
  });
  const logoMat = new THREE.MeshBasicMaterial({
    // only when one is drawn: disposeObject frees what the group holds
    map: withLogo && vents.some((v) => v.logo && v.hood) ? logoTexture() : null,
    side: THREE.DoubleSide,
    transparent: true, // the round logo's square corners
  });
  const logoLine = new THREE.LineBasicMaterial({ color: "#1d4fd8" });
  for (const v of vents) {
    const n = v.normal;
    const at = (p: number[], out: number) =>
      toScene([p[0] + n[0] * out, p[1] + n[1] * out, p[2] + n[2] * out]);
    const [bl, br, tr, tl] = v.corners_mm.map((c) => at(c, VENT_LIFT_MM));
    const quad = new THREE.BufferGeometry().setFromPoints([
      bl,
      br,
      tr,
      bl,
      tr,
      tl,
    ]);
    quad.computeVertexNormals();
    group.add(new THREE.Mesh(quad, opening));
    group.add(
      new THREE.LineLoop(
        new THREE.BufferGeometry().setFromPoints([bl, br, tr, tl]),
        frame,
      ),
    );
    const logo = withLogo ? v.logo : null;
    if (logo && v.hood) {
      // the hood as it hangs from its stitch line (vents.json format 3), see-through so the
      // opening stays visible, the logo on it at the same stand-out
      const [sl, sr] = v.hood.seam_mm;
      const d = v.hood.down;
      const len = v.hood.length_mm;
      const rows = 8;
      const pts: THREE.Vector3[] = [];
      for (let i = 0; i < rows; i++) {
        const row = (k: number) => {
          const s = k / rows;
          const out = VENT_LIFT_MM + hoodOut(s);
          return [sl, sr].map((p) =>
            at(
              [
                p[0] + d[0] * s * len,
                p[1] + d[1] * s * len,
                p[2] + d[2] * s * len,
              ],
              out,
            ),
          );
        };
        const [a0, b0] = row(i);
        const [a1, b1] = row(i + 1);
        pts.push(a0, b0, b1, a0, b1, a1);
      }
      const hoodGeo = new THREE.BufferGeometry().setFromPoints(pts);
      hoodGeo.computeVertexNormals();
      group.add(new THREE.Mesh(hoodGeo, seeThrough));
      const [top, bottom] = logo.below_seam_mm;
      const lift = (p: number[], below: number) =>
        at(p, VENT_LIFT_MM + 1 + hoodOut(below / len));
      const [lbl, lbr, ltr, ltl] = logo.corners_mm;
      const q = [
        lift(lbl, bottom),
        lift(lbr, bottom),
        lift(ltr, top),
        lift(ltl, top),
      ];
      const word = new THREE.BufferGeometry().setFromPoints([
        q[0],
        q[1],
        q[2],
        q[0],
        q[2],
        q[3],
      ]);
      word.setAttribute(
        "uv",
        new THREE.Float32BufferAttribute(
          [0, 0, 1, 0, 1, 1, 0, 0, 1, 1, 0, 1],
          2,
        ),
      );
      const plate = new THREE.Mesh(word, logoMat);
      plate.name = "vent-logo";
      group.add(plate);
      group.add(
        new THREE.LineLoop(
          new THREE.BufferGeometry().setFromPoints(q),
          logoLine,
        ),
      );
      continue;
    }
    // the hood hint: from the opening's top edge, out and down over its upper part
    const mid = (a: number[], b: number[], t: number) =>
      a.map((x, i) => x + (b[i] - x) * t);
    const [cbl, cbr, ctr, ctl] = v.corners_mm;
    const lowL = at(mid(ctl, cbl, 0.35), HOOD_MM);
    const lowR = at(mid(ctr, cbr, 0.35), HOOD_MM);
    const hoodGeo = new THREE.BufferGeometry().setFromPoints([
      tl,
      tr,
      lowR,
      tl,
      lowR,
      lowL,
    ]);
    hoodGeo.computeVertexNormals();
    group.add(new THREE.Mesh(hoodGeo, hood));
  }
  return group;
}

// Dimensions (the owner, 7 Oct 2026): the cover's overall length, depth and height drawn on
// the 3D view, in cm, to compare with the drawing (not only the pieces' sizes).
const DIMS_KEY = "viewer.dims";
const VENT_SIZES_KEY = "viewer.ventSizes"; // the vents' sizes and places (ADR-111)
const saved = (key: string) => {
  try {
    return localStorage.getItem(key) === "1";
  } catch {
    return false;
  }
};
const remember = (key: string, on: boolean) => {
  try {
    localStorage.setItem(key, on ? "1" : "0");
  } catch {
    /* a private window: not remembered */
  }
};
const dimsSaved = () => saved(DIMS_KEY);
// each open side's zipper (zippers.json, ADR-180): on unless switched off in this browser
const ZIPS_KEY = "viewer.zippers";
const zipsSaved = () => {
  try {
    return localStorage.getItem(ZIPS_KEY) !== "0";
  } catch {
    return true;
  }
};

function label(text: string, size: number): THREE.Sprite {
  const c = document.createElement("canvas");
  c.width = 320;
  c.height = 80;
  const g = c.getContext("2d")!;
  g.fillStyle = "rgba(255,255,255,0.92)";
  g.strokeStyle = "#3c443c";
  g.lineWidth = 3;
  g.beginPath();
  g.roundRect(4, 4, 312, 72, 18);
  g.fill();
  g.stroke();
  g.fillStyle = "#1f241f";
  g.font = "600 40px 'Work Sans Variable', system-ui, sans-serif";
  g.textAlign = "center";
  g.textBaseline = "middle";
  g.fillText(text, 160, 42);
  const sprite = new THREE.Sprite(
    new THREE.SpriteMaterial({
      map: new THREE.CanvasTexture(c),
      depthTest: false,
      transparent: true,
    }),
  );
  sprite.scale.set(size, size / 4, 1);
  sprite.renderOrder = 10;
  return sprite;
}

function dimGroup(box: THREE.Box3): THREE.Group {
  const g = new THREE.Group();
  const s = box.getSize(new THREE.Vector3());
  const m = box.min;
  const off = Math.max(s.x, s.z) * 0.06; // the lines stand a little away from the cover
  const mat = new THREE.LineBasicMaterial({
    color: "#c0392b",
    depthTest: false,
  });
  const line = (a: THREE.Vector3, b: THREE.Vector3, text: string) => {
    const tick = new THREE.Vector3().subVectors(b, a).normalize();
    const n =
      Math.abs(tick.y) > 0.9
        ? new THREE.Vector3(1, 0, 0)
        : new THREE.Vector3(0, 1, 0);
    const t = n.clone().multiplyScalar(off * 0.3);
    const geo = new THREE.BufferGeometry().setFromPoints([
      a,
      b,
      a.clone().sub(t),
      a.clone().add(t),
      b.clone().sub(t),
      b.clone().add(t),
    ]);
    const segs = new THREE.LineSegments(geo, mat);
    segs.renderOrder = 9;
    g.add(segs);
    const l = label(text, Math.max(s.x, s.z) * 0.18);
    l.position.copy(a).add(b).multiplyScalar(0.5);
    g.add(l);
  };
  const cm = (v: number) => `${(v * 100).toFixed(1)} cm`; // the scene is in metres
  const y0 = m.y + 0.002;
  line(
    new THREE.Vector3(m.x, y0, box.max.z + off),
    new THREE.Vector3(box.max.x, y0, box.max.z + off),
    cm(s.x),
  );
  line(
    new THREE.Vector3(box.max.x + off, y0, m.z),
    new THREE.Vector3(box.max.x + off, y0, box.max.z),
    cm(s.z),
  );
  line(
    new THREE.Vector3(m.x - off, m.y, box.max.z + off),
    new THREE.Vector3(m.x - off, box.max.y, box.max.z + off),
    cm(s.y),
  );
  return g;
}

// the layers the draped cover takes the place of
const DRAPE_HIDES = ["preview.glb", "panels.glb"];

export function Viewer({
  id,
  files,
  stamp,
  onRain,
  rainBusy,
  onDrape,
  drapeBusy,
  snapshot,
}: {
  id: string;
  files: string[];
  stamp: number;
  onRain?: () => void;
  rainBusy?: boolean;
  onDrape?: (engine?: string) => void;
  drapeBusy?: boolean;
  // set to a function that returns the current view as a PNG data URL (the Desk's pictures)
  snapshot?: MutableRefObject<(() => string | null) | null>;
}) {
  const host = useRef<HTMLDivElement>(null);
  const sceneRef = useRef<THREE.Scene | null>(null);
  const rainAnim = useRef<{
    points: THREE.Points;
    paths: THREE.Vector3[][];
    t: number[];
  } | null>(null);
  const [rain, setRain] = useState<Rain | null>(null);
  const [raining, setRaining] = useState(false);
  const [draping, setDraping] = useState(false);
  const [drape, setDrape] = useState<Drape | null>(null);
  const [water, setWater] = useState(true); // the water heatmap over the draped cover
  const [showVents, setShowVents] = useState(ventsSaved);
  const [showLogo, setShowLogo] = useState(logoSaved);
  const [logoState, setLogoState] = useState<LogoState>("none");
  const [showDims, setShowDims] = useState(dimsSaved);
  const [showZips, setShowZips] = useState(zipsSaved);
  const [unfolding, setUnfolding] = useState(false);
  const [measuring, setMeasuring] = useState(false);
  const [ventSizes, setVentSizes] = useState(() => saved(VENT_SIZES_KEY));
  const [ready, setReady] = useState(0); // the scene exists (counts every new scene)
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const [glError, setGlError] = useState("");
  // the device took the WebGL context away (iPad Safari, short of memory): `glLost` shows
  // "Reload 3D"; `glGen` counts the scenes built anew for that reason (ADR-154)
  const [glLost, setGlLost] = useState(false);
  const [glGen, setGlGen] = useState(0);
  // what hides layers for now, so a layer that loads later (a scene built anew) obeys it too:
  // the drape hides the designed surface and the panels, the unfolded pieces hide them all
  const hiddenBy = useRef({ drape: false, unfold: false });
  const layerVisible = (file: string) =>
    !!shownRef.current[file] &&
    !hiddenBy.current.unfold &&
    !(hiddenBy.current.drape && DRAPE_HIDES.includes(file));
  const frameHooks = useRef<FrameHook[]>([]);
  const cameraRef = useRef<THREE.PerspectiveCamera | null>(null);
  const controlsRef = useRef<OrbitControls | null>(null);
  const drapeAnim = useRef<{
    mesh: THREE.Mesh;
    frames: Float32Array[];
    t: number;
    final: THREE.Object3D | null;
    wet: THREE.Object3D | null;
  } | null>(null);
  const waterRef = useRef(water);
  waterRef.current = water;
  const groups = useRef<Record<string, THREE.Object3D>>({});
  const available = LAYERS.filter((l) => files.includes(l.file));
  const [shown, setShown] = useState<Record<string, boolean>>(
    (): Record<string, boolean> => {
      const panels = files.includes("panels.glb");
      if (files.includes("balloons.glb")) {
        // a table: furniture and balloons, with the cover see-through over them
        return {
          "model.glb": true,
          "balloons.glb": true,
          "chairs.glb": true,
          "preview.glb": true,
          "panels.glb": false,
        };
      }
      return {
        "model.glb": !panels,
        "preview.glb": false,
        "panels.glb": panels,
      };
    },
  );

  useEffect(() => {
    const el = host.current;
    if (!el) return;
    const scene = new THREE.Scene();
    sceneRef.current = scene;
    scene.background = new THREE.Color("#f9f6e8"); // SUNS cream
    const camera = new THREE.PerspectiveCamera(
      40,
      el.clientWidth && el.clientHeight
        ? el.clientWidth / el.clientHeight
        : 4 / 3,
      0.01,
      100,
    );
    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({ antialias: true });
    } catch (e) {
      // no WebGL (switched off, blocked by a policy, no graphics driver): say so here,
      // instead of an error that blanks the whole page (8 Oct 2026, ADR-096)
      const why = e instanceof Error ? e.message : String(e);
      // after a lost context the device may not have the memory back yet: Reload 3D again
      if (glGen > 0) setGlLost(true);
      else setGlError(why);
      if (snapshot)
        snapshot.current = () => {
          throw new Error(`3D (WebGL) does not work in this browser (${why})`);
        };
      return () => {
        if (snapshot) snapshot.current = null;
      };
    }
    const untrack = trackRenderer(renderer);
    setGlError("");
    setGlLost(false);
    const unwatch = watchContext(
      renderer.domElement,
      () => setGlLost(true),
      // given back: build the scene anew rather than trust every buffer came back
      () => setGlGen((g) => g + 1),
    );
    renderer.setPixelRatio(pixelRatio());
    renderer.setSize(el.clientWidth || 1, el.clientHeight || 1);
    el.appendChild(renderer.domElement);
    canvasRef.current = renderer.domElement;
    // for the browser check (e2e/ipad.py): which layers show now
    (
      renderer.domElement as HTMLCanvasElement & {
        visibleLayers?: () => string[];
      }
    ).visibleLayers = () =>
      [
        ...Object.entries(groups.current)
          .filter(([, o]) => o.visible)
          .map(([f]) => f),
        // the draped cover, once it lies in this scene
        ...(drapeAnim.current?.mesh.parent || drapeAnim.current?.final?.parent
          ? ["drape"]
          : []),
      ].sort();
    // for the browser checks (e2e/measure.py): where an engine point (mm, Z up) is on screen
    (
      renderer.domElement as HTMLCanvasElement & {
        coverToScreen?: (p: number[]) => number[];
      }
    ).coverToScreen = (p: number[]) => {
      const q = toScene(p).project(camera);
      const r = renderer.domElement.getBoundingClientRect();
      return [
        r.left + ((q.x + 1) / 2) * r.width,
        r.top + ((1 - q.y) / 2) * r.height,
      ];
    };
    scene.add(new THREE.HemisphereLight("#fffdf6", "#85886f", 1.6)); // warm light, sage ground
    const sun = new THREE.DirectionalLight("#ffffff", 1.4);
    sun.position.set(2, 4, 3);
    scene.add(sun);
    const grid = new THREE.GridHelper(4, 40, "#d6cdb6", "#ebe4d2");
    scene.add(grid);
    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    cameraRef.current = camera;
    controlsRef.current = controls;
    // for the browser check (e2e/vent_logo.py): look straight at a point from 1.2 m along its
    // outward normal (engine mm, Z up)
    (
      renderer.domElement as HTMLCanvasElement & {
        lookAtMm?: (p: number[], n: number[]) => void;
      }
    ).lookAtMm = (p: number[], n: number[]) => {
      const at = toScene(p);
      const dir = toScene([n[0] * 1000, n[1] * 1000, n[2] * 1000]);
      camera.position.copy(at).addScaledVector(dir, 1.2);
      controls.target.copy(at);
      controls.update();
    };
    setReady((n) => n + 1);
    const loader = new GLTFLoader();
    const box = new THREE.Box3();
    let framed = false;
    let alive = true;
    for (const layer of available) {
      loader.load(`${fileUrl(id, layer.file)}?v=${stamp}`, (gltf) => {
        if (!alive) {
          disposeObject(gltf.scene);
          return;
        }
        const root = gltf.scene;
        root.traverse((o) => {
          const mesh = o as THREE.Mesh;
          if (!mesh.isMesh) return;
          const mats = Array.isArray(mesh.material)
            ? mesh.material
            : [mesh.material];
          for (const m of mats) {
            const std = m as THREE.MeshStandardMaterial;
            std.side = THREE.DoubleSide;
            if (layer.opacity < 1) {
              std.transparent = true;
              std.opacity = layer.opacity;
              std.depthWrite = false;
            }
          }
        });
        groups.current[layer.file] = root;
        root.visible = layerVisible(layer.file);
        scene.add(root);
        // how many layers are in (the browser checks wait for the cover)
        const c = renderer.domElement.dataset;
        c.loaded = String(Number(c.loaded ?? 0) + 1);
        if (!framed) {
          box.setFromObject(root);
          const size = box.getSize(new THREE.Vector3()).length();
          const centre = box.getCenter(new THREE.Vector3());
          controls.target.copy(centre);
          camera.position
            .copy(centre)
            .add(new THREE.Vector3(0.6, 0.5, 1.0).multiplyScalar(size));
          grid.position.y = box.min.y;
          framed = true;
        }
      });
    }
    const onResize = () => {
      if (!el.clientWidth || !el.clientHeight) return; // hidden: keep the last size
      camera.aspect = el.clientWidth / el.clientHeight;
      camera.updateProjectionMatrix();
      renderer.setSize(el.clientWidth, el.clientHeight);
    };
    window.addEventListener("resize", onResize);
    const sized =
      typeof ResizeObserver === "undefined"
        ? null
        : // the next frame, not inside the observer: resizing the canvas there makes the
          // observer report again in the same frame (a "loop" error in Safari)
          new ResizeObserver(() => requestAnimationFrame(onResize));
    sized?.observe(el);
    renderer.setAnimationLoop(() => {
      // hidden (a Desk card's other tab): no drawing at all; a snapshot draws by itself
      if (el.closest("[hidden]")) return;
      controls.update();
      const anim = rainAnim.current;
      if (anim) {
        const pos = anim.points.geometry.getAttribute(
          "position",
        ) as THREE.BufferAttribute;
        anim.paths.forEach((path, k) => {
          anim.t[k] += DROP_SPEED;
          if (anim.t[k] >= path.length - 1) anim.t[k] = -Math.random() * 40; // fall again
          const t = Math.max(anim.t[k], 0);
          const i = Math.floor(t);
          const a = path[i];
          const b = path[Math.min(i + 1, path.length - 1)];
          const p = a.clone().lerp(b, t - i);
          if (anim.t[k] < 0) p.y += 0.4; // still falling, above the cover
          pos.setXYZ(k, p.x, p.y, p.z);
        });
        pos.needsUpdate = true;
      }
      const fall = drapeAnim.current;
      if (fall && fall.t < fall.frames.length - 1) {
        fall.t = Math.min(fall.t + DRAPE_SPEED, fall.frames.length - 1);
        const i = Math.floor(fall.t);
        const a = fall.frames[i];
        const b = fall.frames[Math.min(i + 1, fall.frames.length - 1)];
        const w = fall.t - i;
        const pos = fall.mesh.geometry.getAttribute(
          "position",
        ) as THREE.BufferAttribute;
        const arr = pos.array as Float32Array;
        for (let k = 0; k < arr.length; k++) arr[k] = a[k] * (1 - w) + b[k] * w;
        pos.needsUpdate = true;
        fall.mesh.geometry.computeVertexNormals();
        if (fall.t >= fall.frames.length - 1 && fall.final) {
          fall.mesh.visible = false; // the cover as it lies: its folds, or where water goes
          const wetShown = waterRef.current && !!fall.wet;
          fall.final.visible = !wetShown;
          if (fall.wet) fall.wet.visible = wetShown;
        }
      }
      for (const hook of frameHooks.current) hook();
      renderer.render(scene, camera);
    });
    // render and read in the same task: the drawing buffer is still there, so no
    // preserveDrawingBuffer (and its cost on every frame) is needed
    if (snapshot)
      snapshot.current = () => {
        // never drawn on the screen (its tab hidden): a picture of a normal size all the same
        const c = renderer.domElement;
        if (c.width < 2 || c.height < 2) {
          camera.aspect = 4 / 3;
          camera.updateProjectionMatrix();
          renderer.setSize(960, 720, false);
        }
        renderer.render(scene, camera);
        return c.toDataURL("image/png");
      };
    return () => {
      if (snapshot) snapshot.current = null;
      alive = false;
      rainAnim.current = null;
      sceneRef.current = null;
      canvasRef.current = null;
      window.removeEventListener("resize", onResize);
      sized?.disconnect();
      renderer.setAnimationLoop(null);
      if (drapeAnim.current) drapeAnim.current.frames.length = 0;
      drapeAnim.current = null;
      cameraRef.current = null;
      controlsRef.current = null;
      controls.dispose();
      disposeObject(scene);
      scene.clear();
      unwatch(); // the forced loss below is ours, not the device's
      renderer.dispose();
      renderer.forceContextLoss();
      untrack();
      el.removeChild(renderer.domElement);
      groups.current = {};
      frameHooks.current = [];
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id, stamp, files.join(","), glGen]);

  // rain: the blue water surfaces (rain.glb) and drops running down their paths
  useEffect(() => {
    const scene = sceneRef.current;
    if (!scene) return;
    const group = new THREE.Group();
    let alive = true;
    if (raining && rain) {
      const paths = rain.drops
        .slice(0, DROPS_SHOWN)
        .map((d) => d.path.map(toScene))
        .filter((p) => p.length > 1);
      const geo = new THREE.BufferGeometry();
      geo.setAttribute(
        "position",
        new THREE.BufferAttribute(new Float32Array(paths.length * 3), 3),
      );
      const points = new THREE.Points(
        geo,
        new THREE.PointsMaterial({
          color: "#2f7fe0",
          size: 0.025,
          transparent: true,
          opacity: 0.9,
        }),
      );
      group.add(points);
      rainAnim.current = {
        points,
        paths,
        t: paths.map(() => -Math.random() * 60),
      };
      if (files.includes("rain.glb")) {
        new GLTFLoader().load(
          `${fileUrl(id, "rain.glb")}?v=${stamp}`,
          (gltf) => {
            if (alive) group.add(gltf.scene);
            else disposeObject(gltf.scene);
          },
        );
      }
    } else {
      rainAnim.current = null;
    }
    scene.add(group);
    return () => {
      alive = false;
      scene.remove(group);
      disposeObject(group);
      rainAnim.current = null;
    };
  }, [raining, rain, id, stamp, files, glGen]);

  useEffect(() => {
    if (!raining || !files.includes("rain.json")) return;
    fetch(`${fileUrl(id, "rain.json")}?v=${stamp}`)
      .then((r) => (r.ok ? r.json() : null))
      .then(setRain)
      .catch(() => setRain(null));
  }, [raining, id, stamp, files]);

  // drape: the sewn cover falling over the furniture (drape.json, drape.bin, drape.glb)
  useEffect(() => {
    if (!draping || !files.includes("drape.json")) return;
    let alive = true;
    const added: THREE.Object3D[] = [];
    Promise.all([
      fetch(`${fileUrl(id, "drape.json")}?v=${stamp}`).then(
        (r) => r.json() as Promise<Drape>,
      ),
      fetch(`${fileUrl(id, "drape.bin")}?v=${stamp}`).then((r) =>
        r.arrayBuffer(),
      ),
    ])
      .then(([doc, buf]) => {
        const scene = sceneRef.current;
        if (!alive || !scene) return;
        setDrape(doc);
        const n = doc.points_per_frame;
        const q = new Uint16Array(buf);
        const count = Math.floor(q.length / (n * 3));
        const [lo, hi] = doc.frame_box_mm;
        const frames: Float32Array[] = [];
        for (let f = 0; f < count; f++) {
          const out = new Float32Array(n * 3);
          for (let k = 0; k < n; k++) {
            const o = (f * n + k) * 3;
            const x = lo[0] + (q[o] / 65535) * (hi[0] - lo[0]);
            const y = lo[1] + (q[o + 1] / 65535) * (hi[1] - lo[1]);
            const z = lo[2] + (q[o + 2] / 65535) * (hi[2] - lo[2]);
            out[k * 3] = x / 1000; // mm Z up -> m Y up: x, z, -y
            out[k * 3 + 1] = z / 1000;
            out[k * 3 + 2] = -y / 1000;
          }
          frames.push(out);
        }
        const geo = new THREE.BufferGeometry();
        geo.setAttribute(
          "position",
          new THREE.BufferAttribute(frames[0].slice(), 3),
        );
        geo.setIndex(doc.faces.flat());
        geo.computeVertexNormals();
        const mesh = new THREE.Mesh(
          geo,
          new THREE.MeshStandardMaterial({
            color: "#85886f",
            side: THREE.DoubleSide,
            roughness: 0.9,
          }),
        );
        scene.add(mesh);
        added.push(mesh);
        drapeAnim.current = { mesh, frames, t: 0, final: null, wet: null };
        if (files.includes("drape_rain.glb"))
          new GLTFLoader().load(
            `${fileUrl(id, "drape_rain.glb")}?v=${stamp}`,
            (gltf) => {
              if (!alive || !sceneRef.current) {
                disposeObject(gltf.scene);
                return;
              }
              gltf.scene.traverse((o) => {
                const m = o as THREE.Mesh;
                if (m.isMesh)
                  (m.material as THREE.MeshStandardMaterial).side =
                    THREE.DoubleSide;
              });
              gltf.scene.visible = false;
              sceneRef.current.add(gltf.scene);
              added.push(gltf.scene);
              if (drapeAnim.current) drapeAnim.current.wet = gltf.scene;
            },
          );
        new GLTFLoader().load(
          `${fileUrl(id, "drape.glb")}?v=${stamp}`,
          (gltf) => {
            if (!alive || !sceneRef.current) {
              disposeObject(gltf.scene);
              return;
            }
            gltf.scene.traverse((o) => {
              const m = o as THREE.Mesh;
              if (m.isMesh)
                (m.material as THREE.MeshStandardMaterial).side =
                  THREE.DoubleSide;
            });
            gltf.scene.visible = false;
            sceneRef.current.add(gltf.scene);
            added.push(gltf.scene);
            if (drapeAnim.current) drapeAnim.current.final = gltf.scene;
          },
        );
      })
      .catch(() => setDrape(null));
    // the designed surface and the panels make way for the real cover (also the layers of a
    // scene built anew after a lost context, which load later: layerVisible)
    hiddenBy.current.drape = true;
    for (const [file, obj] of Object.entries(groups.current))
      obj.visible = layerVisible(file);
    return () => {
      hiddenBy.current.drape = false;
      alive = false;
      if (drapeAnim.current) drapeAnim.current.frames.length = 0;
      drapeAnim.current = null;
      for (const o of added) {
        o.removeFromParent();
        disposeObject(o);
      }
      added.length = 0;
      for (const [file, obj] of Object.entries(groups.current))
        obj.visible = layerVisible(file);
    };
  }, [draping, id, stamp, files, glGen]);

  useEffect(() => {
    const fall = drapeAnim.current;
    if (!fall || fall.t < fall.frames.length - 1 || !fall.final) return;
    const wetShown = water && !!fall.wet;
    fall.final.visible = !wetShown;
    if (fall.wet) fall.wet.visible = wetShown;
  }, [water]);

  // the air vents, on request (remembered in this browser)
  useEffect(() => {
    const scene = sceneRef.current;
    if (!showVents || !scene || !files.includes("vents.json")) return;
    let alive = true;
    let group: THREE.Group | null = null;
    fetch(`${fileUrl(id, "vents.json")}?v=${stamp}`)
      .then((r) => (r.ok ? r.json() : { vents: [] }))
      .then((doc: { vents: Vent[]; logo?: LogoState }) => {
        if (!alive || !sceneRef.current) return;
        const vents = doc.vents ?? [];
        setLogoState(vents.length ? (doc.logo ?? "missing") : "none");
        group = ventGroup(vents, showLogo);
        group.name = "vents";
        sceneRef.current.add(group);
        // for the browser check (e2e/vent_logo.py): how many logos are drawn
        if (canvasRef.current)
          canvasRef.current.dataset.ventLogos = String(
            group.children.filter((o) => o.name === "vent-logo").length,
          );
      })
      .catch(() => undefined);
    return () => {
      alive = false;
      if (canvasRef.current) canvasRef.current.dataset.ventLogos = "0";
      if (group) {
        scene.remove(group);
        disposeObject(group);
      }
    };
  }, [showVents, showLogo, id, stamp, files, glGen]);

  // each open side's zipper (zippers.json, ADR-180): on by default when the cover has any
  const hasZips = files.includes("zippers.json");
  useEffect(() => {
    const scene = sceneRef.current;
    if (!showZips || !scene || !hasZips) return;
    let alive = true;
    let group: THREE.Group | null = null;
    fetch(`${fileUrl(id, "zippers.json")}?v=${stamp}`)
      .then((r) => (r.ok ? r.json() : { zippers: [] }))
      .then((doc: { zippers?: Zipper[] }) => {
        if (!alive || !sceneRef.current) return;
        group = zipperGroup(doc.zippers ?? []);
        sceneRef.current.add(group);
        // for the browser check (e2e/desk_zip_panel.py): how many zippers are drawn
        if (canvasRef.current)
          canvasRef.current.dataset.zippers = String(group.children.length);
      })
      .catch(() => undefined);
    return () => {
      alive = false;
      if (canvasRef.current) canvasRef.current.dataset.zippers = "0";
      if (group) {
        scene.remove(group);
        disposeObject(group);
      }
    };
  }, [showZips, hasZips, id, stamp, glGen]);

  // the overall dimensions, on request: measured on the cover (its pieces, else its surface)
  useEffect(() => {
    const scene = sceneRef.current;
    if (!showDims || !scene) return;
    let group: THREE.Group | null = null;
    let tries = 0;
    const timer = setInterval(() => {
      const cover =
        groups.current["panels.glb"] ??
        groups.current["preview.glb"] ??
        groups.current["hull.glb"] ??
        groups.current["model.glb"];
      tries += 1;
      if (!cover && tries < 40) return; // still loading
      clearInterval(timer);
      if (!cover || !sceneRef.current) return;
      const box = new THREE.Box3().setFromObject(cover);
      if (box.isEmpty()) return;
      group = dimGroup(box);
      sceneRef.current.add(group);
    }, 250);
    return () => {
      clearInterval(timer);
      if (group) {
        scene.remove(group);
        disposeObject(group);
      }
    };
  }, [showDims, id, stamp, files, glGen]);

  const shownRef = useRef(shown);
  shownRef.current = shown;
  useEffect(() => {
    for (const [file, obj] of Object.entries(groups.current))
      obj.visible = layerVisible(file);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shown]);

  if (!available.length)
    return (
      <p className="muted">Nothing to show yet: the model is being imported.</p>
    );
  const hasRain = files.includes("rain.json");
  const hasDrape = files.includes("drape.json");
  const canUnfold =
    files.includes("finished.json") && files.includes("panels.glb");
  const mode = unfolding
    ? "unfold"
    : draping
      ? "drape"
      : raining
        ? "rain"
        : "design";
  // which cover you look at: one at a time (was four separate buttons)
  const look = (m: string) => {
    setUnfolding(m === "unfold");
    setDraping(m === "drape");
    setRaining(m === "rain");
  };
  const views: [string, string, string][] = [
    ["design", "Design", "The cover as designed"],
    ...(hasRain
      ? [
          ["rain", "Rain", "Where the rain runs off and where it stays"] as [
            string,
            string,
            string,
          ],
        ]
      : []),
    ...(hasDrape
      ? [
          [
            "drape",
            "Drape",
            "The sewn pieces dropped over the furniture: folds and water",
          ] as [string, string, string],
        ]
      : []),
    ...(canUnfold
      ? [
          [
            "unfold",
            "Unfold",
            "Every piece pulled apart and laid flat on a table: its net and cut size, the seam and hem allowances, and where the fabric goes",
          ] as [string, string, string],
        ]
      : []),
  ];
  return (
    <div className="viewer">
      <div className="vbar" role="toolbar" aria-label="3D view">
        <details className="menu" data-menu>
          <summary
            className="btn sm"
            title="Layers, vents and sizes on the cover"
            aria-label="Show"
          >
            <Icon name="menu" /> Show
            <span className="vbar-shown">
              {available
                .filter((l) => shown[l.file])
                .map((l) => l.label)
                .join(", ") || "nothing"}
            </span>
            ▾
          </summary>
          <div className="menu-list">
            <span className="menu-group">Layers</span>
            {available.map((l) => (
              <label key={l.file}>
                <input
                  type="checkbox"
                  checked={!!shown[l.file]}
                  onChange={(e) =>
                    setShown({ ...shown, [l.file]: e.target.checked })
                  }
                />
                {l.label}
              </label>
            ))}
            <span className="menu-group">On the cover</span>
            {files.includes("vents.json") && (
              <label title="Where the air vents sit on the cover: the opening and its hood">
                <input
                  type="checkbox"
                  checked={showVents}
                  onChange={(e) => {
                    setShowVents(e.target.checked);
                    try {
                      localStorage.setItem(
                        VENTS_KEY,
                        e.target.checked ? "1" : "0",
                      );
                    } catch {
                      /* a private window: not remembered */
                    }
                  }}
                />
                Air vents
              </label>
            )}
            {files.includes("vents.json") && (
              <label title="Each vent's logo frame where it sits on the sewn hood, from the cutting file: to check it before approving">
                <input
                  type="checkbox"
                  data-testid="vent-logo-toggle"
                  checked={showLogo && showVents}
                  onChange={(e) => {
                    setShowLogo(e.target.checked);
                    remember(LOGO_KEY, e.target.checked);
                    if (e.target.checked && !showVents) {
                      setShowVents(true);
                      remember(VENTS_KEY, true);
                    }
                  }}
                />
                Logo
              </label>
            )}
            {files.includes("vents.json") && (
              <>
                <label title="Each air vent's opening, its bottom edge above the hem and the distance to the seam or corner on each side, as in the cutting file: to check a sewn cover">
                  <input
                    type="checkbox"
                    data-testid="vent-sizes-toggle"
                    checked={ventSizes}
                    onChange={(e) => {
                      setVentSizes(e.target.checked);
                      remember(VENT_SIZES_KEY, e.target.checked);
                      if (e.target.checked && !showVents) {
                        setShowVents(true);
                        remember(VENTS_KEY, true);
                      }
                    }}
                  />
                  Vent sizes
                </label>
                <Info label="About vent sizes">
                  opening, heights, to the seams
                </Info>
              </>
            )}
            {hasZips && (
              <label title="Where each open side's zipper runs: up the removable wall, over the top and down, a slider at each end">
                <input
                  type="checkbox"
                  data-testid="zippers-toggle"
                  checked={showZips}
                  onChange={(e) => {
                    setShowZips(e.target.checked);
                    remember(ZIPS_KEY, e.target.checked);
                  }}
                />
                Zippers
              </label>
            )}
            <label title="The cover's overall length, depth and height in cm, to compare with the drawing">
              <input
                type="checkbox"
                checked={showDims}
                onChange={(e) => {
                  setShowDims(e.target.checked);
                  try {
                    localStorage.setItem(
                      DIMS_KEY,
                      e.target.checked ? "1" : "0",
                    );
                  } catch {
                    /* a private window: not remembered */
                  }
                }}
              />
              Overall dimensions
            </label>
            <Info label="About navigating the 3D view">
              Drag to turn, scroll to zoom, right-drag to move.
            </Info>
          </div>
        </details>
        {files.includes("vents.json") && (
          <button
            className={`sm ${showVents ? "on" : ""}`}
            aria-pressed={showVents}
            title="Where the air vents sit on the cover: the opening and its hood"
            onClick={() => {
              setShowVents(!showVents);
              remember(VENTS_KEY, !showVents);
            }}
          >
            <Icon name="vents" /> Vents
          </button>
        )}
        {hasZips && (
          <button
            className={`sm ${showZips ? "on" : ""}`}
            aria-pressed={showZips}
            data-testid="zippers-button"
            title="Where each open side's zipper runs: up the removable wall, over the top and down"
            onClick={() => {
              setShowZips(!showZips);
              remember(ZIPS_KEY, !showZips);
            }}
          >
            <Icon name="zipper" /> Zippers
          </button>
        )}
        <button
          className={`sm ${showDims ? "on" : ""}`}
          aria-pressed={showDims}
          title="The cover's overall length, depth and height in cm, to compare with the drawing"
          onClick={() => {
            setShowDims(!showDims);
            remember(DIMS_KEY, !showDims);
          }}
        >
          <Icon name="dimensions" /> Dimensions
        </button>
        {views.length > 1 && (
          <span
            className="seg"
            role="group"
            aria-label="Which cover you look at"
          >
            {views.map(([m, label, title]) => (
              <button
                key={m}
                className={mode === m ? "on" : ""}
                aria-pressed={mode === m}
                title={title}
                onClick={() => look(m)}
              >
                <Icon
                  name={
                    m === "unfold"
                      ? "unfold"
                      : m === "rain"
                        ? "rain"
                        : m === "drape"
                          ? "drape"
                          : "design"
                  }
                />{" "}
                {label}
              </button>
            ))}
          </span>
        )}
        {draping && files.includes("drape_rain.glb") && (
          <label className="vbar-check">
            <input
              type="checkbox"
              checked={water}
              onChange={(e) => setWater(e.target.checked)}
            />{" "}
            Water
          </label>
        )}
        {files.includes("panels.glb") && (
          <button
            className={`sm ${measuring ? "primary" : ""}`}
            data-testid="measure-toggle"
            title="Click two points on the cover: the straight distance, the height difference and the distance along the fabric, in cm"
            onClick={() => setMeasuring(!measuring)}
          >
            <Icon name="measure" /> {measuring ? "Stop measuring" : "Measure"}
          </button>
        )}
        <span className="vbar-grow" />
        {(rainBusy || drapeBusy) && (
          <span className="vbar-busy" role="status">
            <StatusChip
              status="running"
              title={drapeBusy ? "Draping takes about 40 minutes" : undefined}
            >
              {drapeBusy ? "Draping… (about 40 min)" : "Simulating the rain…"}
            </StatusChip>
          </span>
        )}
        {(onRain || onDrape) && (
          <details className="menu right" data-menu>
            <summary className="btn sm ghost">
              <Icon name="simulate" /> Simulate ▾
            </summary>
            <div className="menu-list">
              {onRain && (
                <button
                  disabled={rainBusy}
                  onClick={(e) => {
                    (
                      e.currentTarget.closest("details") as HTMLDetailsElement
                    ).open = false;
                    setDraping(false);
                    setUnfolding(false);
                    setRaining(true);
                    onRain();
                  }}
                >
                  <Icon name="rain" />
                  {rainBusy ? "Simulating…" : hasRain ? "Rain again" : "Rain"}
                  <small>about a minute</small>
                </button>
              )}
              {onDrape && (
                <button
                  disabled={drapeBusy}
                  title="The cut pieces sewn and dropped over the furniture (Style3D, lifelike): folds where there is too much fabric, then the rain on it. About 40 minutes for a sofa; the result is kept, and other work goes on meanwhile."
                  onClick={(e) => {
                    (
                      e.currentTarget.closest("details") as HTMLDetailsElement
                    ).open = false;
                    setDraping(false);
                    onDrape("default");
                  }}
                >
                  <Icon name="drape" />
                  {drapeBusy ? "Draping…" : hasDrape ? "Drape again" : "Drape"}
                  <small>about 40 minutes, in its own queue</small>
                </button>
              )}
            </div>
          </details>
        )}
        {files.includes("panels.glb") && files.includes("checklist.pdf") && (
          <a
            className="btn sm ghost"
            href={fileUrl(id, "checklist.pdf")}
            data-testid="checklist-link"
            title="One sheet for the workshop: the sides of the cover with its vents, and every size to measure on the sewn cover"
          >
            <Icon name="checklist" /> Check list (PDF)
          </a>
        )}
      </div>
      <div className="canvas" ref={host}>
        {showVents && showLogo && logoState === "missing" && (
          <p
            className="viewer-note"
            role="status"
            data-testid="vent-logo-missing"
          >
            Logo position not computed yet: run again
          </p>
        )}
        {glLost && !glError && (
          <GlLost onReload={() => setGlGen((g) => g + 1)} />
        )}
        {glError && (
          <p className="gl-error" role="alert">
            The 3D view needs WebGL, which this browser does not give ({glError}
            ). Turn on “Use graphics acceleration when available” in the
            browser’s settings, or use Chrome or Firefox.
          </p>
        )}
      </div>
      {measuring &&
        ready > 0 &&
        sceneRef.current &&
        cameraRef.current &&
        canvasRef.current && (
          <MeasureTool
            key={`${id}-${stamp}-${ready}`}
            id={id}
            stamp={stamp}
            scene={sceneRef.current}
            camera={cameraRef.current}
            canvas={canvasRef.current}
            pickables={() =>
              Object.values(groups.current).filter((o) => o.visible)
            }
          />
        )}
      {ventSizes &&
        showVents &&
        files.includes("vents.json") &&
        ready > 0 &&
        sceneRef.current &&
        cameraRef.current && (
          <VentSizes
            key={`${id}-${stamp}-${ready}`}
            id={id}
            stamp={stamp}
            scene={sceneRef.current}
            camera={cameraRef.current}
            frameHooks={frameHooks}
          />
        )}
      {unfolding && (
        <UnfoldView
          id={id}
          stamp={stamp}
          scene={sceneRef.current}
          frameHooks={frameHooks}
          camera={cameraRef.current}
          controls={controlsRef.current}
          hideLayers={(hide) => {
            hiddenBy.current.unfold = hide;
            for (const [file, obj] of Object.entries(groups.current))
              obj.visible = layerVisible(file);
          }}
        />
      )}
      {raining && rain && <RainReport rain={rain} />}
      {draping && drape && <DrapeReport drape={drape} water={water} />}
    </div>
  );
}

function DrapeReport({ drape, water }: { drape: Drape; water: boolean }) {
  const ai = drape.ai;
  const wet = drape.wet;
  const folds = ai?.verdict ? ai.verdict !== "good" : drape.fold_share_pct > 10;
  return (
    <section className={`card rain ${folds ? "risk" : "dry"}`}>
      <div className="rain-head">
        <strong>The sewn cover, dropped over the furniture</strong>
        <Info label="About fabric estimates">
          The fabric values are best guesses until the fabric is measured: the
          places of the folds are right, their size is an estimate.
        </Info>
        <span className="muted">
          {drape.engine === "style3d"
            ? "Style3D (lifelike), "
            : "quick solver, "}
          {drape.points.toLocaleString()} points, {drape.seconds_simulated} s of
          falling, worked out in {Math.round(drape.run_s)} s
        </span>
      </div>
      <ul>
        <li>
          <span className="swatch fold" /> Folds (red): {drape.fold_area_m2} m²
          ({drape.fold_share_pct} % of the cover), sharpest {drape.max_fold_deg}
          °. Folds show where a piece has more fabric than the shape needs.
        </li>
        <li>
          Tightest: {drape.max_stretch_pct} % stretch; {drape.tight_share_pct} %
          of the cover near the fabric's limit.
        </li>
        <li>
          Sags up to {(drape.max_sag_mm / 10).toFixed(1)} cm below the designed
          surface (where nothing holds it).
        </li>
        <li>
          Lies on the furniture over {drape.touching_share_pct} % of its points.
        </li>
      </ul>
      {wet && (
        <div className="wet">
          <strong>Rain on the cover as it lies:</strong>{" "}
          {wet.dry
            ? "dry: the water runs off."
            : `${wet.ponds} pond(s), ${wet.pond_volume_l} l (deepest ${(wet.deepest_mm / 10).toFixed(1)} cm), ` +
              `${wet.flat_area_m2} m² flat where water stands` +
              (wet.growing_ponds
                ? `; ${wet.growing_ponds} keep growing under their weight`
                : "") +
              "."}
          {water && (
            <div className="legend">
              <span className="swatch" style={{ background: "#85886f" }} /> runs
              off
              <span className="swatch" style={{ background: "#e6be3c" }} />{" "}
              water streams past
              <span className="swatch" style={{ background: "#e67828" }} />{" "}
              flat: water stands
              <span className="swatch" style={{ background: "#b2281e" }} /> pond
            </div>
          )}
        </div>
      )}
    </section>
  );
}

function RainReport({ rain }: { rain: Rain }) {
  const ai = rain.ai;
  const verdict = ai?.verdict ?? (rain.dry ? "dry" : "risk");
  return (
    <section className={`card rain ${verdict}`}>
      <div className="rain-head">
        <strong>
          {verdict === "dry"
            ? "Dry: the rain runs off"
            : verdict === "wet"
              ? "Water stays on this cover"
              : "Risk of standing water"}
        </strong>
        <Info label="About rain estimates">
          Streams and ponds computed from the cover's shape; the sag estimate
          uses a fabric tension still to be measured. The verdict and advice are
          DeepSeek's.
        </Info>
        <span className="muted">
          {rain.ponds.length} pond{rain.ponds.length === 1 ? "" : "s"} (
          {rain.pond_volume_l} l) · flat {rain.flat_area_m2} m² · off at{" "}
          {Object.entries(rain.exits)
            .filter(([, n]) => n)
            .map(([k, n]) => `${k} ${n}`)
            .join(", ")}
        </span>
      </div>
      {ai?.summary && <p>{ai.summary}</p>}
      {rain.ponds.length > 0 && (
        <ul>
          {rain.ponds.slice(0, 6).map((p, i) => (
            <li key={i}>
              Pond {i + 1}: {p.area_m2} m², up to {p.max_depth_mm} mm deep,{" "}
              {p.volume_l} l; with the fabric sagging {p.volume_with_sag_l} l
              {p.keeps_growing ? " — keeps growing under its weight" : ""}
            </li>
          ))}
        </ul>
      )}
      {rain.seams_along.length > 0 && (
        <p className="muted">
          Water runs along{" "}
          {rain.seams_along
            .map((s) => `${s.seam} (${Math.round(s.run_mm / 10)} cm)`)
            .join(", ")}
          : seams soak there.
        </p>
      )}
      {ai?.risks && ai.risks.length > 0 && (
        <>
          <h4>
            <Icon name="st-warn" /> Risks
          </h4>
          <ul>
            {ai.risks.map((r) => (
              <li key={r}>{r}</li>
            ))}
          </ul>
        </>
      )}
      {ai?.suggestions && ai.suggestions.length > 0 && (
        <>
          <h4>
            <Icon name="ai" /> What would help
          </h4>
          <ul>
            {ai.suggestions.map((r) => (
              <li key={r}>{r}</li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}
