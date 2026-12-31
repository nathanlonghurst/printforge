// Read the mesh the server sends (see colormesh.pack), and light and frame it
// the same way on every page.
import * as THREE from "three";

export function cssVar(name, fallback) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback;
}

export function unpack(buffer) {
  const headerLength = new DataView(buffer).getUint32(0, true);
  const header = JSON.parse(new TextDecoder().decode(new Uint8Array(buffer, 4, headerLength)));
  let offset = 4 + headerLength;
  const box = new THREE.Box3();
  const parts = header.parts.map(({ name, color, triangles, item }) => {
    const positions = new Float32Array(buffer, offset, triangles * 9);
    offset += triangles * 36;
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute("position", new THREE.BufferAttribute(positions, 3));
    geometry.computeVertexNormals();
    geometry.computeBoundingBox();
    box.union(geometry.boundingBox);
    return { name, color, item, geometry };
  });
  return { parts, box };
}

// Only the parts of one object on the build plate ("" = all of them).
export function only(mesh, item) {
  if (!item) return mesh;
  const parts = mesh.parts.filter((p) => p.item === item);
  const box = new THREE.Box3();
  for (const part of parts) box.union(part.geometry.boundingBox);
  return { parts, box };
}

// The print in its own coordinates. `colors` maps a file color ("" = none) to the picked one.
export function buildModel({ parts }, colors) {
  const group = new THREE.Group();
  for (const part of parts) {
    const material = new THREE.MeshStandardMaterial({ metalness: 0.05, roughness: 0.6 });
    const mesh = new THREE.Mesh(part.geometry, material);
    mesh.userData.color = part.color || "";
    group.add(mesh);
  }
  paint(group, colors);
  return group;
}

// Black plastic still shows its edges in real life. On screen, near-black is
// drawn a little lighter so the shape can be seen; the saved color is unchanged.
function liftDark(color) {
  const hsl = color.getHSL({}, THREE.SRGBColorSpace);
  if (hsl.l < 0.4) color.setHSL(hsl.h, hsl.s, 0.22 + 0.45 * hsl.l, THREE.SRGBColorSpace);
}

export function paint(group, colors) {
  for (const mesh of group.children) {
    const own = mesh.userData.color;
    mesh.material.color.set(colors[own] || own || cssVar("--model", "#8fb4ff"));
    liftDark(mesh.material.color);
  }
}

export function dispose(group, geometry = true) {
  for (const mesh of group.children) {
    if (geometry) mesh.geometry.dispose();
    mesh.material.dispose();
  }
}

export function addLights(scene) {
  scene.add(new THREE.HemisphereLight(0xffffff, 0x444450, 2.2));
  const key = new THREE.DirectionalLight(0xffffff, 1.4);
  key.position.set(1, 1.6, 1);
  const fill = new THREE.DirectionalLight(0xffffff, 0.5);
  fill.position.set(-1, 0.6, -1);
  scene.add(key, fill);
}

export const VIEWS = {
  iso: [0.6, 0.7, 1],
  front: [0, 0, 1],
  side: [1, 0, 0],
  top: [0, 1, 0.0001], // not quite straight down, so "up" stays defined
};

// Point the camera at a box given in print coordinates (z up). Returns the target.
export function frame(camera, box, view = "iso") {
  const size = box.getSize(new THREE.Vector3());
  const middle = box.getCenter(new THREE.Vector3());
  const radius = Math.max(size.length() / 2, 0.5);
  // Fit in whichever of the vertical or horizontal field of view is narrower.
  const vFov = (camera.fov * Math.PI) / 180;
  const hFov = 2 * Math.atan(Math.tan(vFov / 2) * camera.aspect);
  const distance = (radius / Math.sin(Math.min(vFov, hFov) / 2)) * 1.1;
  const target = new THREE.Vector3(middle.x, middle.z, -middle.y);
  camera.position.copy(target).add(new THREE.Vector3(...VIEWS[view]).normalize().multiplyScalar(distance));
  camera.near = Math.max(radius / 100, 0.1);
  camera.far = Math.max(radius * 50, 3000);
  camera.lookAt(target);
  camera.updateProjectionMatrix();
  return target;
}
