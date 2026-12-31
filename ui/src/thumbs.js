// Pictures for the library: drawn once per version in the page, then kept on disk.
import * as THREE from "three";
import { api, token } from "./api.js";
import { addLights, buildModel, dispose, frame, unpack } from "./mesh.js";

let studio = null;
let busy = false;
const tried = new Set();

export const thumbUrl = (item) =>
  `/api/m/${item.slug}/thumb?t=${encodeURIComponent(token)}&v=${item.version}-${item.updated}-${item.shot || 0}`;

function getStudio() {
  if (studio) return studio;
  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, preserveDrawingBuffer: true });
  renderer.setSize(640, 480, false);
  const scene = new THREE.Scene();
  addLights(scene);
  const holder = new THREE.Group();
  holder.rotation.x = -Math.PI / 2; // OpenSCAD is Z-up
  scene.add(holder);
  studio = { renderer, scene, holder, camera: new THREE.PerspectiveCamera(30, 4 / 3, 0.1, 5000) };
  return studio;
}

async function takePicture(item) {
  const res = await api(`/api/m/${item.slug}/render`, { method: "POST", body: "{}" });
  if (!res.ok) throw new Error("no mesh");
  const mesh = unpack(await res.arrayBuffer());
  const { renderer, scene, holder, camera } = getStudio();
  const group = buildModel(mesh, item.colors || {});
  holder.add(group);
  frame(camera, mesh.box);
  renderer.render(scene, camera);
  const png = await new Promise((resolve) => renderer.domElement.toBlob(resolve, "image/png"));
  holder.remove(group);
  dispose(group);
  await api(`/api/m/${item.slug}/thumb`, {
    method: "POST",
    headers: { "Content-Type": "image/png", "X-PrintForge-Version": String(item.version) },
    body: png,
  });
}

export async function takePictures(items, onPicture) {
  if (busy) return;
  busy = true;
  try {
    for (const item of items) {
      const key = `${item.slug}@${item.version}@${item.updated}`;
      if (item.has_thumb || tried.has(key)) continue;
      tried.add(key); // one try per version
      try {
        await takePicture(item);
        onPicture({ ...item, has_thumb: true, shot: Date.now() });
      } catch {
        // no picture; the card still works
      }
    }
  } finally {
    busy = false;
  }
}
