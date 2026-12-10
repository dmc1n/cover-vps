// Zippers drawn in 3D (owner, 10 Dec 2026: "we zouden graag de zip in het 3d model in de desk
// laten zien"; ADR-180, ADR-181): an open side's zipper as a tape along the cover, from the hem
// up, over the top and down, with its slider at both hem ends; a zip set's double zipper the
// same way. The runs come from the API in the engine's mm (Z up); the scene is glTF (metres,
// Y up). Imported only by modules lazy3d.tsx loads (three.js).
import * as THREE from "three";

/** One open side's zipper as zippers.json gives it (coverengine.connect.zippers_doc). */
export interface Zipper {
  piece: string;
  id?: string;
  zipper?: string;
  length_mm?: number;
  length_3d_mm?: number;
  run_3d_mm: number[][];
  edges_3d?: { mate: string; range: [number, number] }[];
  source?: string;
}

export const ZIP_COLOUR = "#e58a00"; // the cover's own zipper: amber, clear on every panel colour
export const SLIDER_COLOUR = "#2b2a27";
export const ZIP_RADIUS_M = 0.012; // the tape drawn this thick, clear of the cover either side
const SLIDER_M = 0.03; // a slider drawn as a block this long

/** mm, Z up (the engine) to the scene's metres, Y up: x, z, -y. */
export const mmToScene = (p: number[]) =>
  new THREE.Vector3(p[0] / 1000, p[2] / 1000, -p[1] / 1000);

/** A line (scene points) drawn as a tube of `radius` m. */
export function tube(
  points: THREE.Vector3[],
  radius: number,
  colour: string,
): THREE.Mesh {
  const path = new THREE.CurvePath<THREE.Vector3>();
  for (let k = 1; k < points.length; k++)
    if (points[k].distanceToSquared(points[k - 1]) > 0)
      path.add(new THREE.LineCurve3(points[k - 1], points[k]));
  const geo = new THREE.TubeGeometry(
    path,
    Math.max(points.length * 4, 16),
    radius,
    8,
    false,
  );
  return new THREE.Mesh(
    geo,
    new THREE.MeshStandardMaterial({ color: colour, roughness: 0.5 }),
  );
}

/** A slider at the run's end `at`, the run leaving it towards `next`. */
function slider(at: THREE.Vector3, next: THREE.Vector3): THREE.Mesh {
  const box = new THREE.Mesh(
    new THREE.BoxGeometry(SLIDER_M * 0.7, SLIDER_M, SLIDER_M * 0.7),
    new THREE.MeshStandardMaterial({ color: SLIDER_COLOUR, roughness: 0.4 }),
  );
  const dir = next.clone().sub(at).normalize();
  box.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), dir);
  box.position.copy(at).addScaledVector(dir, SLIDER_M / 2);
  box.name = "zipper-slider";
  return box;
}

/** One zipper run (mm, Z up) as a tape with a slider at both ends. */
export function zipperRun(
  run: number[][],
  colour: string = ZIP_COLOUR,
  radius: number = ZIP_RADIUS_M,
  sliders = true,
): THREE.Group {
  const g = new THREE.Group();
  const pts = run.map(mmToScene);
  if (pts.length < 2) return g;
  const t = tube(pts, radius, colour);
  t.name = "zipper-tape";
  g.add(t);
  if (sliders) {
    g.add(slider(pts[0], pts[1]));
    g.add(slider(pts[pts.length - 1], pts[pts.length - 2]));
  }
  return g;
}

/** Every open side's zipper on one cover (zippers.json). */
export function zipperGroup(zips: Zipper[]): THREE.Group {
  const group = new THREE.Group();
  group.name = "zippers";
  for (const z of zips) {
    const g = zipperRun(z.run_3d_mm);
    g.name = `zipper-${z.piece}`;
    group.add(g);
  }
  return group;
}
