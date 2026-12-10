// The look of a zip set's 3D (ZipSet3D.tsx), the same as the cover's Viewer: the SUNS cream
// background, warm light over a sage ground, the floor grid, and a layer's materials (both
// sides drawn, see-through where the layer asks). Viewer.tsx keeps its own copy of these few
// lines for now (one change to it less while main moves; ADR-181). Imported only by modules
// lazy3d.tsx loads.
import * as THREE from "three";

export const BACKGROUND = "#f9f6e8"; // SUNS cream

/** A layer of a model's files: its label and how see-through it is drawn. */
export interface Layer {
  file: string;
  label: string;
  opacity: number;
}

/** A cover's layers, in the order they load and show. */
export const LAYERS: Layer[] = [
  { file: "model.glb", label: "Furniture", opacity: 1 },
  { file: "balloons.glb", label: "Balloons", opacity: 1 },
  { file: "chairs.glb", label: "Chair space", opacity: 0.35 },
  { file: "preview.glb", label: "Cover surface", opacity: 0.55 },
  { file: "panels.glb", label: "Panels", opacity: 1 },
];

/** Lights, background and grid into a new scene; returns the grid (put on the floor later). */
export function stage(scene: THREE.Scene): THREE.GridHelper {
  scene.background = new THREE.Color(BACKGROUND);
  scene.add(new THREE.HemisphereLight("#fffdf6", "#85886f", 1.6)); // warm light, sage ground
  const sun = new THREE.DirectionalLight("#ffffff", 1.4);
  sun.position.set(2, 4, 3);
  scene.add(sun);
  const grid = new THREE.GridHelper(4, 40, "#d6cdb6", "#ebe4d2");
  scene.add(grid);
  return grid;
}

/** A loaded layer's materials: both sides drawn, see-through below opacity 1. */
export function prepareLayer(root: THREE.Object3D, opacity: number): void {
  root.traverse((o) => {
    const mesh = o as THREE.Mesh;
    if (!mesh.isMesh) return;
    const mats = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
    for (const m of mats) {
      const std = m as THREE.MeshStandardMaterial;
      std.side = THREE.DoubleSide;
      if (opacity < 1) {
        std.transparent = true;
        std.opacity = opacity;
        std.depthWrite = false;
      }
    }
  });
}

/** The camera put to look at `box` from the front right, a little above, the grid on its floor. */
export function frame(
  box: THREE.Box3,
  camera: THREE.PerspectiveCamera,
  target: THREE.Vector3,
  grid: THREE.GridHelper,
): void {
  const size = box.getSize(new THREE.Vector3()).length();
  const centre = box.getCenter(new THREE.Vector3());
  target.copy(centre);
  camera.position
    .copy(centre)
    .add(new THREE.Vector3(0.6, 0.5, 1.0).multiplyScalar(size));
  grid.position.y = box.min.y;
}
