// A zip set in 3D (owner, 4 Dec 2026: "hoe moeten we anders weten hoe het er 3d uitziet"; Rick,
// 10 Dec 2026: "de zip in het 3d model in de desk"; ADR-181). A zip set builds no model of its
// own, so this view shows each member's own furniture and cover (its panels; the draped cover
// as a layer to switch on), each placed with the 4x4 the API works out from the plan (POST
// /api/arrangements/zip3d as placed now, or GET …/<id>/zip3d for a saved one), and the double
// zippers along the joints, on the open sides' own 3D runs (ADR-180). Arrangements → 3D and the
// Desk card's "Zip set in 3D". The look and the Show ▾ menu are the cover's 3D view's
// (view3d.ts); loaded only through lazy3d.tsx.
import * as THREE from "three";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { useEffect, useRef, useState } from "react";
import { fileUrl } from "./api";
import { disposeObject, trackRenderer } from "./dispose3d";
import { GlLost, pixelRatio, watchContext } from "./gl";
import { Icon, Info } from "./icons";
import { frame, LAYERS, prepareLayer, stage, type Layer } from "./view3d";
import { mmToScene, ZIP_COLOUR, ZIP_RADIUS_M, zipperRun } from "./zippers3d";

export interface ZipMember {
  model_id: string;
  x_mm: number;
  y_mm: number;
  rot_deg: number;
  mirror: boolean;
}
interface SceneMember {
  member: number;
  model_id: string;
  files: string[];
  stamp: number;
  matrix: number[]; // row by row: the member's GLBs into the set (metres, Y up)
  label_mm: number[]; // its number, above its furniture (the plan's mm, Z up)
}
interface SceneZipper {
  id: string;
  a: number;
  b: number;
  refused?: string | null;
  length_mm?: number;
  run_mm: number[][]; // along the joint (the plan's mm, Z up)
}
interface SceneSide {
  member: number;
  piece: string;
  run_mm: number[][];
}
interface ZipScene {
  members: SceneMember[];
  zippers: SceneZipper[];
  open_sides: SceneSide[];
}

// the cover's layers (view3d.ts) and the draped cover, which takes the panels' and surface's place
const DRAPED: Layer = { file: "drape.glb", label: "Draped cover", opacity: 1 };
const FILE_LAYERS = [
  ...LAYERS.filter((l) =>
    ["model.glb", "preview.glb", "panels.glb"].includes(l.file),
  ),
  DRAPED,
];
const DRAPE_HIDES = ["preview.glb", "panels.glb"];
// the 3D runs lie on the cut pieces (panels.glb): the draped cover, simulated and maybe older,
// is a layer to switch on, not the default
const LINES: { key: string; label: string; title: string }[] = [
  {
    key: "zippers",
    label: "Double zippers",
    title:
      "Each connection's double zipper along the joint, up the wall and over the top",
  },
  {
    key: "open",
    label: "Free open sides",
    title:
      "Open sides that no other cover zips onto yet: the cover's own zipper, its panel zipped in",
  },
  {
    key: "numbers",
    label: "Numbers",
    title: "Each member's number, as in the plan",
  },
  {
    key: "seeThrough",
    label: "See-through cover",
    title: "The covers drawn see-through, so the furniture shows inside them",
  },
];
const SEE_THROUGH = 0.45; // the covers' opacity when see-through
const SOLID = ["panels.glb", "drape.glb"]; // the cover files drawn solid unless see-through

/** A cover file's copy see-through or solid (its materials are its file's, shared). */
function seeThrough(root: THREE.Object3D, on: boolean): void {
  root.traverse((o) => {
    const mesh = o as THREE.Mesh;
    if (!mesh.isMesh) return;
    const mats = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
    for (const m of mats) {
      m.transparent = on;
      m.opacity = on ? SEE_THROUGH : 1;
      m.depthWrite = !on;
      m.needsUpdate = true;
    }
  });
}
const ZIP_RADIUS = 0.016; // m: the double zipper drawn a little thicker than a cover's own

const token = (name: string, fallback: string) => {
  const v = getComputedStyle(document.documentElement)
    .getPropertyValue(name)
    .trim();
  return v || fallback;
};

function number(text: string, colour: string): THREE.Sprite {
  const c = document.createElement("canvas");
  c.width = c.height = 128;
  const g = c.getContext("2d");
  if (g) {
    g.fillStyle = colour;
    g.beginPath();
    g.arc(64, 64, 56, 0, Math.PI * 2);
    g.fill();
    g.fillStyle = "#ffffff";
    g.font = "bold 72px system-ui, sans-serif";
    g.textAlign = "center";
    g.textBaseline = "middle";
    g.fillText(text, 64, 68);
  }
  const s = new THREE.Sprite(
    new THREE.SpriteMaterial({
      map: new THREE.CanvasTexture(c),
      depthTest: false,
    }),
  );
  s.scale.set(0.22, 0.22, 1);
  s.renderOrder = 10;
  return s;
}

export function ZipSet3D({
  members,
  saved,
  colours,
  className = "",
}: {
  members: ZipMember[];
  saved?: string | null; // a saved zip set's id: read it as kept (viewers may not POST)
  colours: string[];
  className?: string;
}) {
  const host = useRef<HTMLDivElement>(null);
  const [data, setData] = useState<ZipScene | null>(null);
  const [error, setError] = useState("");
  const [glError, setGlError] = useState("");
  const [glLost, setGlLost] = useState(false);
  const [glGen, setGlGen] = useState(0);
  const [ready, setReady] = useState(0);
  const sceneRef = useRef<{
    scene: THREE.Scene;
    camera: THREE.PerspectiveCamera;
    controls: OrbitControls;
    grid: THREE.GridHelper;
    canvas: HTMLCanvasElement;
    load: (url: string) => Promise<THREE.Object3D | null>;
    framed: boolean;
  } | null>(null);
  const setRef = useRef<THREE.Group | null>(null);
  const anyDrape = !!data?.members.some((m) => m.files.includes("drape.glb"));
  const [shown, setShown] = useState<Record<string, boolean>>({
    "model.glb": true,
    "preview.glb": false,
    "panels.glb": true,
    "drape.glb": false,
    zippers: true,
    open: true,
    numbers: true,
    seeThrough: false,
  });
  const shownRef = useRef(shown);
  shownRef.current = shown;

  // what the set looks like: asked again a moment after the members stop moving
  const placement = JSON.stringify(members);
  useEffect(() => {
    if (!members.length) {
      setData(null);
      return;
    }
    let alive = true;
    const t = setTimeout(
      () => {
        const r = saved
          ? fetch(`/api/arrangements/${saved}/zip3d`)
          : fetch("/api/arrangements/zip3d", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ members }),
            });
        r.then(async (res) => {
          const body = await res.json().catch(() => ({}));
          if (!res.ok) throw new Error(body.detail ?? `${res.status}`);
          if (alive) {
            setData(body as ZipScene);
            setError("");
          }
        }).catch((e) => alive && setError(String(e.message ?? e)));
      },
      data ? 400 : 0,
    );
    return () => {
      alive = false;
      clearTimeout(t);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [placement, saved]);

  // the scene: built once (again after a lost context), the members put in below
  useEffect(() => {
    const el = host.current;
    if (!el) return;
    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({ antialias: true });
    } catch (e) {
      const why = e instanceof Error ? e.message : String(e);
      if (glGen > 0) setGlLost(true);
      else setGlError(why);
      return;
    }
    const untrack = trackRenderer(renderer);
    setGlError("");
    setGlLost(false);
    const unwatch = watchContext(
      renderer.domElement,
      () => setGlLost(true),
      () => setGlGen((g) => g + 1),
    );
    const scene = new THREE.Scene();
    const grid = stage(scene);
    const camera = new THREE.PerspectiveCamera(
      40,
      el.clientWidth && el.clientHeight
        ? el.clientWidth / el.clientHeight
        : 4 / 3,
      0.01,
      200,
    );
    camera.position.set(3, 2.5, 5);
    renderer.setPixelRatio(pixelRatio());
    renderer.setSize(el.clientWidth || 1, el.clientHeight || 1);
    renderer.domElement.dataset.testid = "zip-3d-canvas";
    el.appendChild(renderer.domElement);
    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    // each file loaded once, its members' copies share its geometry and materials
    const loader = new GLTFLoader();
    const sources = new Map<string, Promise<THREE.Object3D | null>>();
    const load = (url: string) => {
      let p = sources.get(url);
      if (!p) {
        p = new Promise<THREE.Object3D | null>((ok) =>
          loader.load(
            url,
            (gltf) => ok(gltf.scene),
            undefined,
            () => ok(null),
          ),
        );
        sources.set(url, p);
      }
      return p;
    };
    sceneRef.current = {
      scene,
      camera,
      controls,
      grid,
      canvas: renderer.domElement,
      load,
      framed: false,
    };
    setReady((n) => n + 1);
    const onResize = () => {
      if (!el.clientWidth || !el.clientHeight) return;
      camera.aspect = el.clientWidth / el.clientHeight;
      camera.updateProjectionMatrix();
      renderer.setSize(el.clientWidth, el.clientHeight);
    };
    window.addEventListener("resize", onResize);
    const sized =
      typeof ResizeObserver === "undefined"
        ? null
        : new ResizeObserver(() => requestAnimationFrame(onResize));
    sized?.observe(el);
    renderer.setAnimationLoop(() => {
      if (el.closest("[hidden]")) return;
      controls.update();
      renderer.render(scene, camera);
    });
    return () => {
      sceneRef.current = null;
      setRef.current = null;
      window.removeEventListener("resize", onResize);
      sized?.disconnect();
      renderer.setAnimationLoop(null);
      controls.dispose();
      disposeObject(scene);
      scene.clear();
      // the loaded files' own objects (the copies in the scene share them: freed once above,
      // a file still loading is freed when it comes in)
      for (const p of sources.values())
        void p.then((o) => {
          if (o) disposeObject(o);
        });
      unwatch();
      renderer.dispose();
      renderer.forceContextLoss();
      untrack();
      el.removeChild(renderer.domElement);
    };
  }, [glGen]);

  // the members, their covers and the zippers, put in again when the set changes
  useEffect(() => {
    const s = sceneRef.current;
    if (!s || !data) return;
    const set = new THREE.Group();
    set.name = "zip-set";
    const ok = token("--ok", "#18753a");
    const bad = token("--bad", "#d1001f");
    let alive = true;
    let pending = 0;
    let loaded = 0;
    const done = () => {
      s.canvas.dataset.loaded = String(loaded);
      s.canvas.dataset.pending = String(pending);
      if (pending > 0 || s.framed) return;
      // the first time everything is in: look at the whole set
      const box = new THREE.Box3().setFromObject(set);
      if (!box.isEmpty()) {
        frame(box, s.camera, s.controls.target, s.grid);
        s.framed = true;
      }
    };
    for (const m of data.members) {
      const g = new THREE.Group();
      g.name = `member-${m.member + 1}`;
      g.matrixAutoUpdate = false;
      const e = m.matrix;
      g.matrix.set(
        e[0], e[1], e[2], e[3],
        e[4], e[5], e[6], e[7],
        e[8], e[9], e[10], e[11],
        e[12], e[13], e[14], e[15],
      ); // prettier-ignore
      set.add(g);
      for (const layer of FILE_LAYERS) {
        if (!m.files.includes(layer.file)) continue;
        pending++;
        void s
          .load(`${fileUrl(m.model_id, layer.file)}?v=${m.stamp}`)
          .then((src) => {
            pending--;
            if (!alive || !src) return done();
            const copy = src.clone(true);
            // the first copy decides the shared materials (prepareLayer is idempotent)
            prepareLayer(copy, layer.opacity);
            copy.userData.file = layer.file;
            copy.userData.drape = m.files.includes("drape.glb");
            copy.visible = visibleFile(layer.file, copy.userData.drape);
            if (SOLID.includes(layer.file))
              seeThrough(copy, !!shownRef.current.seeThrough);
            g.add(copy);
            loaded++;
            done();
          });
      }
      const n = number(
        String(m.member + 1),
        colours[m.member % colours.length],
      );
      n.position.copy(mmToScene(m.label_mm));
      n.userData.file = "numbers";
      n.visible = shownRef.current.numbers;
      set.add(n);
    }
    for (const z of data.zippers) {
      const t = zipperRun(z.run_mm, z.refused ? bad : ok, ZIP_RADIUS);
      t.userData.file = "zippers";
      t.name = `zipper-${z.id}`;
      t.visible = shownRef.current.zippers;
      set.add(t);
    }
    for (const o of data.open_sides) {
      const t = zipperRun(o.run_mm, ZIP_COLOUR, ZIP_RADIUS_M);
      t.userData.file = "open";
      t.name = `open-${o.member}-${o.piece}`;
      t.visible = shownRef.current.open;
      set.add(t);
    }
    s.scene.add(set);
    setRef.current = set;
    (s.canvas as HTMLCanvasElement & { zipSet?: () => unknown }).zipSet =
      () => ({
        members: data.members.length,
        zippers: data.zippers.length,
        loaded,
        pending,
      });
    done();
    return () => {
      alive = false;
      set.removeFromParent();
      // only what this set made itself: the files' geometry and materials are shared
      set.traverse((o) => {
        const mesh = o as THREE.Mesh & THREE.Sprite;
        const line = o.parent?.userData.file;
        if ((line === "zippers" || line === "open") && mesh.isMesh) {
          mesh.geometry.dispose();
          (mesh.material as THREE.Material).dispose();
        } else if (o.userData.file === "numbers") {
          const mat = mesh.material as THREE.SpriteMaterial;
          mat.map?.dispose();
          mat.dispose();
        }
      });
      if (setRef.current === set) setRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, ready]);

  // a file layer shows when it is on; the draped cover takes the panels' and surface's place
  function visibleFile(file: string, hasDrape: boolean): boolean {
    const on = shownRef.current;
    if (!on[file]) return false;
    return !(hasDrape && on["drape.glb"] && DRAPE_HIDES.includes(file));
  }
  useEffect(() => {
    const set = setRef.current;
    if (!set) return;
    set.traverse((o) => {
      const f = o.userData.file as string | undefined;
      if (!f) return;
      if (f === "seeThrough") return;
      o.visible = f.endsWith(".glb")
        ? visibleFile(f, !!o.userData.drape)
        : !!shown[f];
      if (SOLID.includes(f)) seeThrough(o, !!shown.seeThrough);
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shown]);

  const has = (f: string) => !!data?.members.some((m) => m.files.includes(f));
  const layers = [...FILE_LAYERS.filter((l) => has(l.file))];
  const zips = data?.zippers ?? [];
  const summary =
    [
      ...layers.map((l) => [l.file, l.label]),
      ...LINES.map((l) => [l.key, l.label]),
    ]
      .filter(([k]) => shown[k])
      .map(([, l]) => l)
      .join(", ") || "nothing";
  return (
    <div className={`viewer zip-3d ${className}`} data-testid="zip-3d">
      <div className="vbar" role="toolbar" aria-label="3D view of the zip set">
        <details className="menu" data-menu>
          <summary
            className="btn sm"
            title="The furniture, each member's cover and the zippers"
            aria-label="Show"
          >
            <Icon name="menu" /> Show
            <span className="vbar-shown">{summary}</span>▾
          </summary>
          <div className="menu-list">
            <span className="menu-group">Layers</span>
            {layers.map((l) => (
              <label key={l.file}>
                <input
                  type="checkbox"
                  data-testid={`zip-3d-layer-${l.file}`}
                  checked={!!shown[l.file]}
                  onChange={(e) =>
                    setShown({ ...shown, [l.file]: e.target.checked })
                  }
                />
                {l.label}
              </label>
            ))}
            <span className="menu-group">On the set</span>
            {LINES.map((l) => (
              <label key={l.key} title={l.title}>
                <input
                  type="checkbox"
                  checked={!!shown[l.key]}
                  onChange={(e) =>
                    setShown({ ...shown, [l.key]: e.target.checked })
                  }
                />
                {l.label}
              </label>
            ))}
            <Info label="About navigating the 3D view">
              Drag to turn, scroll to zoom, right-drag to move.
            </Info>
          </div>
        </details>
        <span className="vbar-grow" />
        <span className="muted" data-testid="zip-3d-facts">
          {data
            ? `${data.members.length} covers, ${zips.length} double zipper${zips.length === 1 ? "" : "s"}`
            : "Loading…"}
          {data && !anyDrape && " · panels (no drape yet)"}
        </span>
        <Info label="About the zip set in 3D">
          each cover as placed in the plan; the zipper runs up the joint, over
          the top and down
        </Info>
      </div>
      <div className="canvas" ref={host}>
        {error && (
          <p className="viewer-note" role="alert">
            {error}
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
    </div>
  );
}
