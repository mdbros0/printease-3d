import {
  BufferAttribute, BufferGeometry, Color, DoubleSide, EdgesGeometry, FrontSide, GridHelper, InstancedBufferAttribute,
  InstancedBufferGeometry, LineBasicMaterial, LineLoop, LineSegments, Mesh, MeshBasicMaterial, PerspectiveCamera,
  PlaneGeometry, Scene, ShaderMaterial, SphereGeometry, Vector3, WebGLRenderer,
} from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { colourFor, makeContext, type ColourContext, type Mode } from "./palette";
import { paintAlpha } from "./live";
import type { Toolpath } from "./toolpath";

export const BED = 256;
const NO_PRINT = { x0: 246, x1: 256, y0: 0, y1: 20 };
const DEFAULT_WIDTH = 0.45;
const BIG = 150_000; // segments: past this the preview trades anti-aliasing and sharpness for speed

/** Unit extrusion: a top and two side faces (6 triangles instead of a box's 12). For big files, the top plus one thin
 *  two-sided wall down the middle (4 triangles; the top alone left see-through gaps between layers seen from the side). */
export function strip(sides: boolean, wall = false): BufferGeometry {
  const pos: number[] = [], nor: number[] = [], idx: number[] = [];
  const quad = (c: number[][], n: number[], flip = false) => {
    const b = pos.length / 3;
    for (const v of c) { pos.push(...v); nor.push(...n); }
    if (flip) idx.push(b, b + 2, b + 1, b, b + 3, b + 2);
    else idx.push(b, b + 1, b + 2, b, b + 2, b + 3);
  };
  quad([[-0.5, -0.5, 0.5], [0.5, -0.5, 0.5], [0.5, 0.5, 0.5], [-0.5, 0.5, 0.5]], [0, 0, 1]);
  if (sides) {
    quad([[0.5, -0.5, -0.5], [-0.5, -0.5, -0.5], [-0.5, -0.5, 0.5], [0.5, -0.5, 0.5]], [0, -1, 0], true);
    quad([[-0.5, 0.5, -0.5], [0.5, 0.5, -0.5], [0.5, 0.5, 0.5], [-0.5, 0.5, 0.5]], [0, 1, 0], true);
  }
  if (wall && !sides) quad([[-0.5, 0, -0.5], [0.5, 0, -0.5], [0.5, 0, 0.5], [-0.5, 0, 0.5]], [0, 1, 0]);
  const g = new BufferGeometry();
  g.setAttribute("position", new BufferAttribute(new Float32Array(pos), 3));
  g.setAttribute("normal", new BufferAttribute(new Float32Array(nor), 3));
  g.setIndex(idx);
  return g;
}

// Extrusions are drawn as one instanced unit strip (see strip()) per segment. The per-instance start/end positions are the
// toolpath's own Float32Arrays (no copy), the box is stretched in the vertex shader, and an instance with
// colour alpha 0 (hidden type/tool) or an index below uFirst (not in the shown layer range) is moved off screen;
// a low alpha (GHOST_ALPHA, live view: layers still to print) is drawn faint.
const VERT = /* glsl */ `
attribute vec3 aStart;
attribute vec3 aEnd;
attribute float aH;
attribute float aW;
attribute vec4 aColor;
uniform float uFirst;
varying vec3 vColor;
varying float vLight;
varying float vAlpha;
void main() {
  vAlpha = aColor.a;
  if (float(gl_InstanceID) < uFirst || aColor.a < 0.08) {
    gl_Position = vec4(2.0, 2.0, 2.0, 1.0);
    vColor = vec3(0.0);
    vLight = 0.0;
    return;
  }
  vec2 d = aEnd.xy - aStart.xy;
  float len = length(d);
  vec2 dir = len > 1e-5 ? d / len : vec2(1.0, 0.0);
  vec2 perp = vec2(-dir.y, dir.x);
  float w = aW > 0.0 ? aW * 0.01 : ${DEFAULT_WIDTH.toFixed(2)};
  vec3 mid = (aStart + aEnd) * 0.5;
  mid.z -= aH * 0.5;
  vec3 p = mid + vec3(dir, 0.0) * position.x * (len + w * 0.5) + vec3(perp, 0.0) * position.y * w + vec3(0.0, 0.0, 1.0) * position.z * aH;
  vec3 n = vec3(dir, 0.0) * normal.x + vec3(perp, 0.0) * normal.y + vec3(0.0, 0.0, 1.0) * normal.z;
  float l = max(dot(n, normalize(vec3(-0.35, -0.55, 0.75))), 0.0);
  float fill = max(dot(n, normalize(vec3(0.6, 0.4, 0.3))), 0.0);
  vLight = 0.5 + 0.5 * l + 0.12 * fill;
  vColor = aColor.rgb;
  gl_Position = projectionMatrix * modelViewMatrix * vec4(p, 1.0);
}`;
const FRAG = /* glsl */ `
varying vec3 vColor;
varying float vLight;
varying float vAlpha;
void main() {
  vec3 c = vColor * min(vLight, 1.0);
  float a = vAlpha;
  if (a < 0.5) { c = vec3(0.35, 0.6, 0.95) * min(vLight, 1.0); a = 0.04; }   // still to print: faint blue (no filament is drawn in it)
  else if (a < 0.995) { c = mix(c, vec3(1.0), 0.6); a = 1.0; }    // printing now: bright
  gl_FragColor = vec4(c, a);
}`;

/** Where to point the camera: the bed centre, backed off by k (>= 1) when the toolpath is bigger than the bed. */
export function frame(tp: Toolpath): { cx: number; cy: number; k: number; r: number } {
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity, z1 = 0;
  for (const a of [tp.segStart, tp.segEnd]) {
    for (let i = 0; i < a.length; i += 3) {
      const x = a[i], y = a[i + 1], z = a[i + 2];
      if (x < x0) x0 = x; if (x > x1) x1 = x;
      if (y < y0) y0 = y; if (y > y1) y1 = y;
      if (z > z1) z1 = z;
    }
  }
  if (!(x1 >= x0)) return { cx: BED / 2, cy: BED / 2, k: 1, r: BED * 0.72 };
  const extent = Math.max(x1 - x0, y1 - y0, z1);
  const k = Math.max(1, extent / (BED * 0.8));
  const r = Math.max(BED * 0.72, Math.hypot(x1 - x0, y1 - y0, z1) / 2 * 1.1); // radius of what must stay inside the depth range
  return k > 1 ? { cx: (x0 + x1) / 2, cy: (y0 + y1) / 2, k, r } : { cx: BED / 2, cy: BED / 2, k: 1, r };
}

export class ToolpathScene {
  private renderer: WebGLRenderer;
  private scene = new Scene();
  private camera: PerspectiveCamera;
  private controls: OrbitControls;
  private geometry = new InstancedBufferGeometry();
  private material: ShaderMaterial;
  private travelLine: LineSegments;
  private marker: Mesh;
  private colours: Uint8Array;
  private ctx: ColourContext;
  private mode: Mode = "filament";
  private toolColours: string[] = [];
  private hiddenTypes = new Set<number>();
  private hiddenTools = new Set<number>();
  private layer: number;
  private oneLayer = false;
  private live = false;
  private ghostFrom: number | null = null;
  private currentFrom: number | null = null;
  private livePrinted = true;
  private liveGhosts = true;
  private frac = 1;
  private raf = 0;
  private fullRatio = 1;
  private disposed = false;
  private radius = BED;
  private centre = new Vector3();
  private extras: { dispose(): void }[] = [];

  constructor(private canvas: HTMLCanvasElement, private tp: Toolpath) {
    const nseg = tp.type.length;
    this.layer = Math.max(1, tp.layers.length);
    const big = nseg > BIG;
    this.renderer = new WebGLRenderer({ canvas, antialias: true }) // smooths the moiré of thin lines; big models still draw at 1x while the view moves;
    this.fullRatio = Math.min(window.devicePixelRatio || 1, big ? 1.5 : 2);
    this.renderer.setPixelRatio(this.fullRatio);
    this.scene.background = new Color("#0e0e10");
    // A model scaled past the bed would fill or overflow the fixed bed view: back the camera off to fit it (one pass over the points).
    const f = frame(tp);
    this.camera = new PerspectiveCamera(35, 1, 1, 3000 * f.k);
    this.radius = f.r;
    this.centre.set(f.cx, f.cy, 0);
    this.camera.up.set(0, 0, 1);
    this.camera.position.set(f.cx, f.cy - BED * 1.05 * f.k, BED * 1.05 * f.k);
    this.controls = new OrbitControls(this.camera, canvas);
    this.controls.target.set(f.cx, f.cy, 0);
    this.controls.enableDamping = true;
    this.controls.maxPolarAngle = Math.PI * 0.499;
    this.controls.addEventListener("change", this.requestRender);
    if (big) { // while a finger moves the view, draw at 1x; the sharp frame follows when it lets go
      this.controls.addEventListener("start", () => { this.renderer.setPixelRatio(1); this.resize(); });
      this.controls.addEventListener("end", () => { this.renderer.setPixelRatio(this.fullRatio); this.resize(); });
    }
    this.controls.update();

    this.addBed();

    // Instance buffers: positions are shared with the toolpath, only height and colour are built here.
    const box = strip(!big, big);
    this.geometry.index = box.index;
    this.geometry.setAttribute("position", box.getAttribute("position"));
    this.geometry.setAttribute("normal", box.getAttribute("normal"));
    const heights = new Float32Array(nseg);
    const { layers } = tp;
    for (let l = 0; l < layers.length; l++) {
      const end = l + 1 < layers.length ? layers[l + 1].firstSeg : nseg;
      heights.fill(layers[l].height > 0 ? layers[l].height : 0.2, layers[l].firstSeg, end);
    }
    this.geometry.setAttribute("aStart", new InstancedBufferAttribute(tp.segStart, 3));
    this.geometry.setAttribute("aEnd", new InstancedBufferAttribute(tp.segEnd, 3));
    this.geometry.setAttribute("aH", new InstancedBufferAttribute(heights, 1));
    this.geometry.setAttribute("aW", new InstancedBufferAttribute(tp.width, 1));
    this.colours = new Uint8Array(nseg * 4);
    this.geometry.setAttribute("aColor", new InstancedBufferAttribute(this.colours, 4, true));
    this.geometry.instanceCount = nseg;
    this.material = new ShaderMaterial({ vertexShader: VERT, fragmentShader: FRAG, uniforms: { uFirst: { value: 0 } }, side: big ? DoubleSide : FrontSide });
    const mesh = new Mesh(this.geometry, this.material);
    mesh.frustumCulled = false;
    this.scene.add(mesh);
    this.extras.push(box);

    const nt = tp.travStart.length / 3;
    const tv = new Float32Array(nt * 6);
    for (let i = 0; i < nt; i++) {
      tv.set(tp.travStart.subarray(i * 3, i * 3 + 3), i * 6);
      tv.set(tp.travEnd.subarray(i * 3, i * 3 + 3), i * 6 + 3);
    }
    const tg = new BufferGeometry();
    tg.setAttribute("position", new BufferAttribute(tv, 3));
    this.travelLine = new LineSegments(tg, new LineBasicMaterial({ color: "#38bdf8", transparent: true, opacity: 0.75 }));
    this.travelLine.frustumCulled = false;
    this.travelLine.visible = false;
    this.scene.add(this.travelLine);
    this.extras.push(tg, this.travelLine.material as LineBasicMaterial);

    this.marker = new Mesh(new SphereGeometry(0.9, 12, 8), new MeshBasicMaterial({ color: "#ffffff" }));
    this.marker.visible = false;
    this.scene.add(this.marker);
    this.extras.push(this.marker.geometry, this.marker.material as MeshBasicMaterial);

    this.ctx = makeContext(tp, this.toolColours);
    this.paint(true);
    this.apply();
    this.resize();
  }

  private addBed() {
    const plane = new Mesh(new PlaneGeometry(BED, BED), new MeshBasicMaterial({ color: "#1c1e26", side: DoubleSide }));
    plane.position.set(BED / 2, BED / 2, -0.1);
    const corner = new Mesh(
      new PlaneGeometry(NO_PRINT.x1 - NO_PRINT.x0, NO_PRINT.y1 - NO_PRINT.y0),
      new MeshBasicMaterial({ color: "#ef4444", transparent: true, opacity: 0.4, side: DoubleSide }),
    );
    corner.position.set((NO_PRINT.x0 + NO_PRINT.x1) / 2, (NO_PRINT.y0 + NO_PRINT.y1) / 2, -0.05);
    const grid = new GridHelper(BED, 8, 0x2a2e3a, 0x2a2e3a);
    grid.rotation.x = Math.PI / 2;
    grid.position.set(BED / 2, BED / 2, -0.02);
    const outline = new LineLoop(
      new EdgesGeometry(new PlaneGeometry(BED, BED)), new LineBasicMaterial({ color: "#3d4252" }));
    outline.position.set(BED / 2, BED / 2, 0);
    this.scene.add(plane, corner, grid, outline);
    this.extras.push(plane.geometry, plane.material as MeshBasicMaterial, corner.geometry, corner.material as MeshBasicMaterial,
      grid.geometry, grid.material as LineBasicMaterial, outline.geometry, outline.material as LineBasicMaterial);
  }

  setMode(mode: Mode, toolColours: string[]) {
    this.mode = mode;
    this.toolColours = toolColours;
    this.ctx = makeContext(this.tp, toolColours);
    this.paint(true);
    this.requestRender();
  }

  setHidden(types: Set<number>, tools: Set<number>) {
    this.hiddenTypes = new Set(types);
    this.hiddenTools = new Set(tools);
    this.paint(false);
    this.requestRender();
  }

  setTravel(on: boolean) { this.travelLine.visible = on; this.requestRender(); }
  setOneLayer(on: boolean) { this.oneLayer = on; this.apply(); }
  setLayer(n: number) {
    this.layer = Math.min(Math.max(1, Math.round(n)), Math.max(1, this.tp.layers.length));
    this.apply();
  }
  setPath(fraction: number) { this.frac = Math.min(1, Math.max(0, fraction)); this.apply(); }
  /** Live view: layers above the current one are drawn faint instead of hidden. */
  setLive(on: boolean) {
    if (on === this.live) return;
    this.live = on;
    this.material.transparent = on;
    this.material.needsUpdate = true;
    this.apply();
  }

  /** Live view: show or hide the printed layers and the layers still to print (the layer printing now always shows). */
  setLiveParts(printed: boolean, ghosts: boolean) {
    this.livePrinted = printed; this.liveGhosts = ghosts;
    this.apply();
  }

  /** Rewrite the colour attribute in place: RGB when the mode changed, alpha (visibility) always. */
  private paint(rgb: boolean) {
    const { tp, colours: c } = this;
    const n = tp.type.length;
    if (rgb) {
      for (let i = 0; i < n; i++) {
        const o = i * 4, col = colourFor(this.mode, i, tp, this.ctx);
        c[o] = col[0]; c[o + 1] = col[1]; c[o + 2] = col[2];
      }
    }
    paintAlpha(c, tp.type, tp.tool, this.hiddenTypes, this.hiddenTools, this.ghostFrom, this.currentFrom);
    (this.geometry.getAttribute("aColor") as InstancedBufferAttribute).needsUpdate = true;
  }

  /** Layer / path / 1-layer state -> instance count, first-instance uniform and travel draw range. */
  private apply() {
    const { layers } = this.tp;
    const nseg = this.tp.type.length;
    const ntrav = this.tp.travStart.length / 3;
    if (!layers.length) { this.geometry.instanceCount = 0; this.travelLine.geometry.setDrawRange(0, 0); this.requestRender(); return; }
    const l = layers[this.layer - 1];
    const next = this.layer < layers.length ? layers[this.layer] : null;
    const segEnd = next ? next.firstSeg : nseg;
    const travEnd = next ? next.firstTravel : ntrav;
    const segCount = l.firstSeg + Math.floor((segEnd - l.firstSeg) * this.frac);
    const travCount = l.firstTravel + Math.floor((travEnd - l.firstTravel) * this.frac);
    const onlyHere = this.oneLayer || (this.live && !this.livePrinted);
    const segFirst = onlyHere ? l.firstSeg : 0;
    const travFirst = onlyHere ? l.firstTravel : 0;
    this.geometry.instanceCount = this.live && this.liveGhosts ? nseg : segCount;
    const ghostFrom = this.live ? segCount : null;
    const currentFrom = this.live ? l.firstSeg : null;
    if (ghostFrom !== this.ghostFrom || currentFrom !== this.currentFrom) {
      this.ghostFrom = ghostFrom; this.currentFrom = currentFrom; this.paint(false);
    }
    this.material.uniforms.uFirst.value = segFirst;
    this.travelLine.geometry.setDrawRange(travFirst * 2, Math.max(0, travCount - travFirst) * 2);
    const showMarker = this.frac < 1 && segCount > l.firstSeg;
    this.marker.visible = showMarker;
    if (showMarker) {
      const i = (segCount - 1) * 3;
      this.marker.position.set(this.tp.segEnd[i], this.tp.segEnd[i + 1], this.tp.segEnd[i + 2]);
    }
    this.requestRender();
  }

  resize() {
    const w = this.canvas.clientWidth, h = this.canvas.clientHeight;
    if (w === 0 || h === 0) return;
    this.renderer.setSize(w, h, false);
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
    this.requestRender();
  }

  private requestRender = () => {
    if (this.raf || this.disposed) return;
    this.raf = requestAnimationFrame(() => {
      this.raf = 0;
      if (this.disposed) return;
      this.controls.update();
      this.fitDepth();
      this.renderer.render(this.scene, this.camera);
    });
  };

  /** Phone GPUs often have a 16-bit depth buffer: with near 1 / far 3000 layers 0.2 mm apart fight each other (speckles, flashing).
   *  Keep the depth range tight around the model, which is cheap and recomputed as the camera moves. */
  private fitDepth() {
    const d = this.camera.position.distanceTo(this.centre); // from the model, not the pan target, so panning cannot clip it
    const near = Math.max(1, d - this.radius), far = d + this.radius;
    if (Math.abs(near - this.camera.near) > 0.5 || Math.abs(far - this.camera.far) > 0.5) {
      this.camera.near = near; this.camera.far = far; this.camera.updateProjectionMatrix();
    }
  }

  dispose() {
    this.disposed = true;
    if (this.raf) cancelAnimationFrame(this.raf);
    this.controls.removeEventListener("change", this.requestRender);
    this.controls.dispose();
    this.geometry.dispose();
    this.material.dispose();
    for (const e of this.extras) e.dispose();
    this.renderer.dispose();
    this.renderer.forceContextLoss();
  }
}
