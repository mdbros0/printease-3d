import {
  AmbientLight, BufferAttribute, EdgesGeometry, LineSegments, LineBasicMaterial, BufferGeometry, Color, DirectionalLight, DoubleSide, GridHelper, Matrix3, Mesh, MeshLambertMaterial,
  PerspectiveCamera, Plane, PlaneGeometry, MeshBasicMaterial, Raycaster, Scene, Vector2, Vector3, WebGLRenderer,
} from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { isMarkBox, isSupportHere, marksOf, type Marks, type PartInfo, type PartsFile } from "./parts";
import { MARK_COLOURS, OWN_COLOUR, OWN_LIGHT } from "./markColours";
import { onDark } from "../preview/palette";

export const BED = 256;
const NO_PRINT = { x0: 246, x1: 256, y0: 0, y1: 20 };
const GREY = "#9ca3af";

export interface PlateEdit { include: boolean; transform: number[] }

/** Read-only three.js view of a plate: bed, no-print corner and the parts at their (edited) poses. */
export class PlateScene {
  private renderer: WebGLRenderer;
  private scene = new Scene();
  private camera: PerspectiveCamera;
  private controls: OrbitControls;
  private meshes = new Map<string, Mesh>();
  private extras: { dispose(): void }[] = [];
  private raf = 0;
  private disposed = false;
  private down: [number, number] | null = null;
  private drag: { id: string; last: Vector3; moved: boolean } | null = null;
  private selected?: string;
  private flags: Record<string, "off" | "corner" | null> = {};
  private tinted = new Set<string>();
  private ghosts = false;
  private edits: Record<string, PlateEdit> = {};
  private floor = new Plane(new Vector3(0, 0, 1), 0);
  /** Dragging a part on the bed moves it (editor only); the orbit controls pause while a part is held. */
  draggable = false;
  onDrag?: (id: string, dx: number, dy: number) => void;
  private raycaster = new Raycaster();

  constructor(private canvas: HTMLCanvasElement, parts: PartInfo[], file: PartsFile, filament: Record<number, string>,
    private onPick?: (id: string, normal?: [number, number, number]) => void) {
    this.renderer = new WebGLRenderer({ canvas, antialias: true });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    this.scene.background = new Color("#0e0e10");
    this.camera = new PerspectiveCamera(35, 1, 1, 3000);
    this.camera.up.set(0, 0, 1);
    this.camera.position.set(BED / 2, -BED * 0.55, BED * 1.05);
    this.controls = new OrbitControls(this.camera, canvas);
    this.controls.target.set(BED / 2, BED / 2, 0);
    this.controls.enableDamping = true;
    this.controls.maxPolarAngle = Math.PI * 0.499;
    this.controls.addEventListener("change", this.requestRender);
    this.controls.update();
    this.scene.add(new AmbientLight("#ffffff", 1.6));
    const sun = new DirectionalLight("#ffffff", 2.2);
    sun.position.set(-0.35 * BED, -0.55 * BED, BED);
    this.scene.add(sun);
    this.addBed();
    for (const p of parts) this.addPart(p, file, filament);
    canvas.addEventListener("pointerdown", this.onDown, true); // before OrbitControls, so a held part can pause orbiting
    canvas.addEventListener("pointerup", this.onUp);
    canvas.addEventListener("pointermove", this.onMove);
    canvas.addEventListener("pointercancel", this.onCancel);
    this.resize();
  }

  private addBed() {
    const plate = new Mesh(new PlaneGeometry(BED, BED), new MeshBasicMaterial({ color: "#1c1c20" }));
    plate.position.set(BED / 2, BED / 2, -0.05);
    const grid = new GridHelper(BED, BED / 16, "#3a3a42", "#26262c");
    grid.rotation.x = Math.PI / 2;
    grid.position.set(BED / 2, BED / 2, 0);
    const w = NO_PRINT.x1 - NO_PRINT.x0, h = NO_PRINT.y1 - NO_PRINT.y0;
    const zone = new Mesh(new PlaneGeometry(w, h), new MeshBasicMaterial({ color: "#ef4444", transparent: true, opacity: 0.35 }));
    zone.position.set(NO_PRINT.x0 + w / 2, NO_PRINT.y0 + h / 2, 0.05);
    this.scene.add(plate, grid, zone);
  }

  private outline?: LineSegments;

  private addPart(p: PartInfo, file: PartsFile, filament: Record<number, string>) {
    const n = p.count;
    const geo = new BufferGeometry();
    geo.setAttribute("position", new BufferAttribute(file.positions.subarray(p.offset * 9, (p.offset + n) * 9), 3));
    const base = new Color(onDark(filament[p.colours[0]] ?? GREY));
    const cache = new Map<number, Color>();
    const colours = new Float32Array(n * 9);
    for (let i = 0; i < n; i++) {
      const f = file.colours[p.offset + i];
      let c = base;
      if (f) {
        if (!cache.has(f)) cache.set(f, filament[f] ? new Color(onDark(filament[f])) : base);
        c = cache.get(f)!;
      }
      for (let v = 0; v < 3; v++) colours.set([c.r, c.g, c.b], i * 9 + v * 3);
    }
    geo.setAttribute("color", new BufferAttribute(colours, 3));
    geo.computeVertexNormals();
    const mesh = new Mesh(geo, new MeshLambertMaterial({ vertexColors: true, side: DoubleSide }));
    mesh.matrixAutoUpdate = false;
    mesh.userData.id = p.id;
    mesh.frustumCulled = false;
    this.setPose(mesh, p.transform);
    this.scene.add(mesh);
    this.meshes.set(p.id, mesh);
    this.extras.push(geo, mesh.material as MeshLambertMaterial);
  }

  // The 3MF matrix is row-vector order (translation in the last row); three reads the same 16 numbers column-major.
  private setPose(mesh: Mesh, m: number[]) {
    mesh.matrix.fromArray(m);
    mesh.matrixWorldNeedsUpdate = true;
  }

  setEdits(parts: PartInfo[], edits: Record<string, PlateEdit>) {
    this.edits = edits;
    for (const p of parts) {
      const mesh = this.meshes.get(p.id);
      if (!mesh) continue;
      this.setPose(mesh, edits[p.id]?.transform ?? p.transform);
    }
    this.restyle();
  }

  setSelected(id?: string) { this.selected = id; this.restyle(); }
  /** Parts outside the bed or in the no-print corner are drawn red. */
  setFlags(flags: Record<string, "off" | "corner" | null>) { this.flags = flags; this.restyle(); }
  /** Parts with settings of their own get a violet tint. */
  setTinted(ids: string[]) { this.tinted = new Set(ids); this.restyle(); }
  /** Show skipped parts as faint ghosts instead of hiding them. */
  setGhosts(on: boolean) { this.ghosts = on; this.restyle(); }

  private marks: { mesh: Mesh; id: string }[] = [];
  /** Tint the faces the designer painted for support, and show the enforcer and blocker boxes. */
  setMarks(marks: Marks | null) {
    for (const { mesh } of this.marks) {
      mesh.removeFromParent();
      mesh.geometry.dispose();
      (mesh.material as MeshLambertMaterial).dispose();
    }
    this.marks = [];
    for (const [id, parent] of marks ? this.meshes : []) {
      const m = marksOf(marks!, id);
      if (!m) continue;
      for (const box of [false, true]) {
        const mesh = this.markMesh(m.file, m.part, box);
        if (!mesh) continue;
        parent.add(mesh);
        this.marks.push({ mesh, id });
      }
    }
    this.restyle();
  }

  private markMesh(file: PartsFile, p: PartInfo, box: boolean): Mesh | null {
    const at: number[] = [];
    for (let i = p.offset; i < p.offset + p.count; i++) if (isMarkBox(file.colours[i]) === box) at.push(i);
    if (!at.length) return null;
    const pos = new Float32Array(at.length * 9), colours = new Float32Array(at.length * 9);
    const yes = new Color(MARK_COLOURS.support), no = new Color(MARK_COLOURS.none);
    at.forEach((t, i) => {
      pos.set(file.positions.subarray(t * 9, t * 9 + 9), i * 9);
      const c = isSupportHere(file.colours[t]) ? yes : no;
      for (let v = 0; v < 3; v++) colours.set([c.r, c.g, c.b], i * 9 + v * 3);
    });
    const geo = new BufferGeometry();
    geo.setAttribute("position", new BufferAttribute(pos, 3));
    geo.setAttribute("color", new BufferAttribute(colours, 3));
    geo.computeVertexNormals();
    // the paint lies on the model's own faces: pulled about half a millimetre to the front so it always shows
    const mesh = new Mesh(geo, new MeshLambertMaterial({ vertexColors: true, side: DoubleSide,
      ...(box ? { transparent: true, opacity: 0.35, depthWrite: false } : { polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -100 }) }));
    mesh.frustumCulled = false;
    return mesh;
  }

  private restyle() {
    for (const { mesh, id } of this.marks) mesh.visible = this.edits[id]?.include ?? true;
    for (const [pid, mesh] of this.meshes) {
      const include = this.edits[pid]?.include ?? true;
      const mat = mesh.material as MeshLambertMaterial;
      mesh.visible = include || this.ghosts;
      mat.transparent = !include;
      mat.opacity = include ? 1 : 0.18;
      mat.emissive.set(this.flags[pid] ? "#ef4444" : pid === this.selected ? "#2563eb" : this.tinted.has(pid) ? OWN_COLOUR : "#000000");
      mat.color.set(this.tinted.has(pid) && pid !== this.selected && !this.flags[pid] ? OWN_LIGHT : "#ffffff");   // a glow alone does not show on white
      mat.emissiveIntensity = this.flags[pid] ? 1 : pid === this.selected ? 0.45 : 0.35;
    }
    this.outline?.removeFromParent();
    this.outline?.geometry.dispose();
    (this.outline?.material as LineBasicMaterial | undefined)?.dispose();
    this.outline = undefined;
    const sel = this.selected ? this.meshes.get(this.selected) : undefined;
    if (sel && sel.visible) {
      const line = new LineSegments(new EdgesGeometry(sel.geometry, 25), new LineBasicMaterial({ color: "#facc15", depthTest: false }));
      line.renderOrder = 10;
      sel.add(line);
      this.outline = line;
    }
    this.requestRender();
  }

  resize() {
    const w = this.canvas.clientWidth || 300, h = this.canvas.clientHeight || 300;
    this.renderer.setSize(w, h, false);
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
    this.requestRender();
  }

  private ray(e: PointerEvent) {
    const r = this.canvas.getBoundingClientRect();
    this.raycaster.setFromCamera(new Vector2(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1), this.camera);
  }
  private hit(e: PointerEvent) {
    this.ray(e);
    const meshes = [...this.meshes.values()].filter((m) => m.visible && (this.edits[m.userData.id as string]?.include ?? true));
    for (const m of meshes) m.updateMatrixWorld(true);
    return this.raycaster.intersectObjects(meshes, false)[0];
  }
  private floorPoint(e: PointerEvent) {
    this.ray(e);
    return this.raycaster.ray.intersectPlane(this.floor, new Vector3());
  }

  private onDown = (e: PointerEvent) => {
    if (!e.isPrimary) return; // a second finger is a pinch
    this.down = [e.clientX, e.clientY];
    if (!this.draggable || e.button !== 0) return;
    const hit = this.hit(e);
    if (!hit) return;
    this.floor.constant = -hit.point.z; // drag in the plane through the grabbed point
    const at = this.floorPoint(e);
    if (!at) return;
    this.drag = { id: hit.object.userData.id as string, last: at, moved: false };
    this.controls.enabled = false;
    this.canvas.setPointerCapture?.(e.pointerId);
  };
  private onMove = (e: PointerEvent) => {
    const d = this.drag;
    if (!d || !this.down || Math.hypot(e.clientX - this.down[0], e.clientY - this.down[1]) <= 5) return;
    const at = this.floorPoint(e);
    if (!at) return;
    d.moved = true;
    this.onDrag?.(d.id, at.x - d.last.x, at.y - d.last.y);
    d.last = at;
  };
  private onCancel = () => {
    this.down = null; this.drag = null;
    this.controls.enabled = true;
  };
  private onUp = (e: PointerEvent) => {
    if (!e.isPrimary) return;
    const d = this.down, dragged = this.drag?.moved;
    this.down = null; this.drag = null;
    this.controls.enabled = true;
    if (!d || dragged || Math.hypot(e.clientX - d[0], e.clientY - d[1]) > 5 || !this.onPick) return; // a drag orbits or moves, it does not pick
    const hit = this.hit(e);
    if (!hit) return;
    let normal: [number, number, number] | undefined;
    if (hit.face) {
      const v = hit.face.normal.clone().applyMatrix3(new Matrix3().getNormalMatrix(hit.object.matrixWorld)).normalize();
      normal = [v.x, v.y, v.z];
    }
    this.onPick(hit.object.userData.id as string, normal);
  };

  private requestRender = () => {
    if (this.raf || this.disposed) return;
    this.raf = requestAnimationFrame(() => {
      this.raf = 0;
      if (this.disposed) return;
      this.controls.update();
      this.renderer.render(this.scene, this.camera);
    });
  };

  dispose() {
    this.disposed = true;
    if (this.raf) cancelAnimationFrame(this.raf);
    this.canvas.removeEventListener("pointerdown", this.onDown, true);
    this.canvas.removeEventListener("pointerup", this.onUp);
    this.canvas.removeEventListener("pointermove", this.onMove);
    this.canvas.removeEventListener("pointercancel", this.onCancel);
    this.controls.removeEventListener("change", this.requestRender);
    this.controls.dispose();
    for (const { mesh } of this.marks) { mesh.geometry.dispose(); (mesh.material as MeshLambertMaterial).dispose(); }
    for (const e of this.extras) e.dispose();
    this.renderer.dispose();
    this.renderer.forceContextLoss();
  }
}
