// The 3D space. React tells it what is in it; it reports clicks and moves.
//
// A placement {x, y, z, rx, ry, rz} is what OpenSCAD's translate() and rotate()
// take, around the print's own origin. On screen a print turns around its
// middle, because its origin is often a corner; place() and origin() convert.
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { TransformControls } from "three/examples/jsm/controls/TransformControls.js";
import { addLights, buildModel, cssVar, dispose, frame, only, paint } from "./mesh.js";

const rad = THREE.MathUtils.degToRad;
const deg = THREE.MathUtils.radToDeg;
const tidy = (n) => Math.round(n * 1000) / 1000 || 0;
const turnOf = (p) => new THREE.Quaternion().setFromEuler(new THREE.Euler(rad(p.rx), rad(p.ry), rad(p.rz), "ZYX"));

export class Stage {
  constructor(container, { onSelect, onMove }) {
    this.container = container;
    this.onSelect = onSelect;
    this.onMove = onMove;
    this.objects = new Map(); // id -> { holder, model, box, middle }
    this.selected = null;
    this.queued = false;
    this.fixed = false; // an object by itself has nowhere to go: only the camera moves

    this.scene = new THREE.Scene();
    this.camera = new THREE.PerspectiveCamera(45, 1, 0.1, 5000);
    this.camera.position.set(140, 120, 160);
    this.renderer = new THREE.WebGLRenderer({ antialias: true });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    const canvas = this.renderer.domElement;
    container.prepend(canvas);
    addLights(this.scene);

    // OpenSCAD is Z-up, three.js is Y-up: turn the whole bed instead of every print.
    this.bed = new THREE.Group();
    this.bed.rotation.x = -Math.PI / 2;
    this.scene.add(this.bed);
    this.bed.updateMatrixWorld();

    // Order matters: a press on a print, then on the arrows, then on empty space.
    canvas.addEventListener("pointerdown", (event) => this.press(event));
    this.arrows = new TransformControls(this.camera, canvas);
    this.arrows.setTranslationSnap(1);
    this.arrows.setRotationSnap(rad(5));
    this.arrows.setSize(0.8);
    this.orbit = new OrbitControls(this.camera, canvas);
    this.orbit.enableDamping = true;
    this.arrows.addEventListener("dragging-changed", ({ value }) => {
      this.orbit.enabled = !value;
      if (!value && this.selected) this.onMove(this.selected, this.origin(this.selected), true);
    });
    this.arrows.addEventListener("objectChange", () => {
      if (this.selected) this.onMove(this.selected, this.origin(this.selected), false);
      this.outline();
    });
    this.arrows.addEventListener("change", () => this.draw());
    this.orbit.addEventListener("change", () => this.draw());
    canvas.addEventListener("webglcontextrestored", () => this.draw());
    this.scene.add(this.arrows.getHelper());

    this.box = new THREE.Box3Helper(new THREE.Box3(), 0x3e8bff);
    this.box.visible = false;
    this.bed.add(this.box);
    this.theme();
    this.watcher = new ResizeObserver(() => this.resize());
    this.watcher.observe(container);
    this.resize();
  }

  destroy() {
    this.watcher.disconnect();
    this.arrows.dispose();
    this.orbit.dispose();
    for (const id of [...this.objects.keys()]) this.remove(id);
    this.renderer.dispose();
    this.renderer.domElement.remove();
  }

  // Draw only when something changed. A constant 60 fps loop drains batteries and
  // makes the page crawl on computers without a graphics card.
  draw() {
    if (this.queued) return;
    this.queued = true;
    requestAnimationFrame(() => {
      this.queued = false;
      this.orbit.update(); // still gliding after a drag? fires "change", which queues the next frame
      this.renderer.render(this.scene, this.camera);
    });
  }

  resize() {
    const { clientWidth: w, clientHeight: h } = this.container;
    if (!w || !h) return;
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
    this.renderer.setSize(w, h);
    this.draw();
  }

  theme(colorsById = {}) {
    this.scene.background = new THREE.Color(cssVar("--viewer-bg", "#fafafa"));
    if (this.grid) {
      this.scene.remove(this.grid);
      this.grid.geometry.dispose();
      this.grid.material.dispose();
    }
    const color = new THREE.Color(cssVar("--grid", "#d9d9d9"));
    this.grid = new THREE.GridHelper(400, 40, color, color);
    this.scene.add(this.grid);
    for (const [id, one] of this.objects) paint(one.model, colorsById[id] || {});
    this.draw();
  }

  // ---- prints ------------------------------------------------------------
  // full: everything in the file, kept so switching to one item of it is instant.
  show(id, full, item, colors, placement) {
    const mesh = only(full, item);
    let one = this.objects.get(id);
    if (one) {
      one.holder.remove(one.model);
      dispose(one.model, false);
      if (one.full !== full) for (const part of one.full.parts) part.geometry.dispose();
    } else {
      one = { holder: new THREE.Group() };
      one.holder.userData.id = id;
      this.bed.add(one.holder);
      this.objects.set(id, one);
    }
    one.full = full;
    one.box = mesh.box;
    one.middle = mesh.box.getCenter(new THREE.Vector3());
    one.model = buildModel(mesh, colors);
    one.model.position.copy(one.middle).negate();
    one.holder.add(one.model);
    this.place(id, placement);
  }

  remove(id) {
    const one = this.objects.get(id);
    if (!one) return;
    if (this.selected === id) this.select(null);
    this.bed.remove(one.holder);
    dispose(one.model, false);
    for (const part of one.full.parts) part.geometry.dispose();
    this.objects.delete(id);
    this.draw();
  }

  hide(id, hidden) {
    const one = this.objects.get(id);
    if (!one || one.holder.visible === !hidden) return;
    one.holder.visible = !hidden;
    this.draw();
  }

  paint(id, colors) {
    const one = this.objects.get(id);
    if (one) paint(one.model, colors);
    this.draw();
  }

  place(id, placement) {
    const one = this.objects.get(id);
    if (!one) return;
    one.holder.quaternion.copy(turnOf(placement));
    one.holder.position.copy(one.middle).applyQuaternion(one.holder.quaternion).add(new THREE.Vector3(placement.x, placement.y, placement.z));
    one.holder.updateMatrixWorld(true);
    this.outline();
    this.draw();
  }

  origin(id) {
    const { holder, middle } = this.objects.get(id);
    const e = new THREE.Euler().setFromQuaternion(holder.quaternion, "ZYX");
    const at = middle.clone().applyQuaternion(holder.quaternion).negate().add(holder.position);
    return { x: tidy(at.x), y: tidy(at.y), z: tidy(at.z), rx: tidy(deg(e.x)), ry: tidy(deg(e.y)), rz: tidy(deg(e.z)) };
  }

  // The same placement with another turn, keeping the middle where it is.
  turned(id, placement, turn) {
    const one = this.objects.get(id);
    const next = { ...placement, ...turn };
    if (!one) return next;
    const before = one.middle.clone().applyQuaternion(turnOf(placement));
    const shift = before.sub(one.middle.clone().applyQuaternion(turnOf(next)));
    return { ...next, x: tidy(next.x + shift.x), y: tidy(next.y + shift.y), z: tidy(next.z + shift.z) };
  }

  // Exact box around one print, or all of them, in print coordinates (z up).
  bounds(id) {
    const out = new THREE.Box3();
    const point = new THREE.Vector3();
    const toBed = this.bed.matrixWorld.clone().invert();
    for (const [key, one] of this.objects) {
      if (id !== undefined && key !== id) continue;
      one.holder.updateMatrixWorld(true);
      const straight = Math.abs(one.holder.quaternion.w) > 0.9999999;
      if (straight) {
        out.union(one.box.clone().translate(one.holder.position.clone().sub(one.middle)));
        continue;
      }
      for (const mesh of one.model.children) {
        const m = toBed.clone().multiply(mesh.matrixWorld);
        const at = mesh.geometry.attributes.position;
        for (let i = 0; i < at.count; i++) out.expandByPoint(point.fromBufferAttribute(at, i).applyMatrix4(m));
      }
    }
    return out;
  }

  // ---- looking and choosing ----------------------------------------------
  view(name = "iso") {
    const box = this.bounds();
    if (box.isEmpty()) return;
    this.orbit.target.copy(frame(this.camera, box, name));
    this.orbit.update();
    this.draw();
  }

  select(id) {
    this.selected = this.objects.has(id) ? id : null;
    if (this.selected) this.arrows.attach(this.objects.get(id).holder);
    else this.arrows.detach();
    this.outline();
    this.draw();
  }

  tool(mode) {
    this.arrows.setMode(mode);
    this.draw();
  }

  outline() {
    this.box.visible = Boolean(this.selected);
    if (this.selected) this.box.box.copy(this.bounds(this.selected)).expandByScalar(0.5);
  }

  ray(clientX, clientY) {
    const r = this.renderer.domElement.getBoundingClientRect();
    const caster = new THREE.Raycaster();
    caster.setFromCamera(new THREE.Vector2(((clientX - r.left) / r.width) * 2 - 1, 1 - ((clientY - r.top) / r.height) * 2), this.camera);
    return caster;
  }

  hit(caster) {
    return caster.intersectObjects([...this.objects.values()].filter((o) => o.holder.visible).map((o) => o.model), true)[0];
  }

  // Where something dropped at this pixel should stand: on the bed, on top of a
  // print, or on the floor inside one.
  spot(clientX, clientY) {
    const caster = this.ray(clientX, clientY);
    let hit = this.hit(caster);
    if (hit && hit.face.normal.clone().transformDirection(hit.object.matrixWorld).y < 0.7) {
      const down = new THREE.Raycaster(new THREE.Vector3(hit.point.x, 1e4, hit.point.z), new THREE.Vector3(0, -1, 0));
      hit = this.hit(down) || hit; // a wall: stand on what is under that spot
    }
    const at = hit ? hit.point : caster.ray.intersectPlane(new THREE.Plane(new THREE.Vector3(0, 1, 0), 0), new THREE.Vector3());
    if (!at || at.length() > 5000) return { x: 0, y: 0, z: 0 };
    return { x: Math.round(at.x), y: Math.round(-at.z), z: tidy(Math.max(at.y, 0)) };
  }

  // Drag a print by its body: it slides at its own height.
  press(event) {
    if (event.button !== 0 || this.arrows.axis) return;
    const hit = this.fixed ? undefined : this.hit(this.ray(event.clientX, event.clientY));
    let owner = hit?.object;
    while (owner && !owner.userData.id) owner = owner.parent;
    const id = owner?.userData.id;
    const from = { x: event.clientX, y: event.clientY };
    const plane = hit && new THREE.Plane(new THREE.Vector3(0, 1, 0), -hit.point.y);
    const start = id && this.origin(id);
    let moved = false;
    if (id) this.orbit.enabled = false;

    const move = (e) => {
      if (!moved && Math.hypot(e.clientX - from.x, e.clientY - from.y) < 4) return;
      if (!moved && id) this.onSelect(id);
      moved = true;
      if (!id) return; // the camera is turning
      const at = this.ray(e.clientX, e.clientY).ray.intersectPlane(plane, new THREE.Vector3());
      if (!at || at.length() > 5000) return;
      const step = e.altKey ? 100 : 1; // hold Alt/Option for fine moves
      const next = {
        ...start,
        x: tidy(start.x + Math.round((at.x - hit.point.x) * step) / step),
        y: tidy(start.y - Math.round((at.z - hit.point.z) * step) / step),
      };
      this.place(id, next);
      this.onMove(id, next, false);
    };
    const up = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      window.removeEventListener("pointercancel", up);
      this.orbit.enabled = true;
      if (!moved) this.onSelect(id || null);
      else if (id) this.onMove(id, this.origin(id), true);
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
    window.addEventListener("pointercancel", up);
  }
}
