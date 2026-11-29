/**
 * The state space of a real model, drawn with WebGL.
 *
 * Points are states and lines are steps. A `View` says what is lit and where the camera is, and the
 * page moves between views as the reader scrolls. Random runs are simulated here, on the same graph.
 */
import raw from "./state-space.json";

function unpack<T>(text: string, type: new (buffer: ArrayBuffer) => T): T {
  const binary = atob(text), bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
  return new type(bytes.buffer);
}

export const facts = { states: raw.states, steps: raw.steps, free: raw.free, bad: raw.bad, depth: raw.depth, run: raw.path.length - 1 };

export interface View {
  /** Turns around the long axis and the upright axis, in degrees. */
  pitch: number; yaw: number;
  zoom: number;
  /** Where the middle of the figure is on the screen, from -1 to 1. */
  x: number; y: number;
  /** How bright a state is that nothing has reached. */
  dark: number;
  /** Runs without a fault. */
  tests: number;
  /** The search has reached this depth. */
  wave: number;
  bad: number;
  /** Steps of the recorded run that are drawn. */
  run: number;
  /** How far the camera follows the run. */
  follow: number;
}

export interface Report { tests: number; seen: number; visited: number; broken: number }

const VERTEX = `
attribute vec3 at; attribute float depth, kind, heat;
uniform mat4 camera; uniform float dark, tests, wave, bad, size, calm;
varying vec4 tint; varying float glow;
void main() {
  gl_Position = camera * vec4(at, 1.0);
  float free = mod(kind, 2.0), broken = step(1.5, kind);
  float reached = smoothstep(depth - 0.6, depth + 0.4, wave);
  float front = reached * exp(-max(wave - depth, 0.0) * 1.1) * (1.0 - calm);
  float near = clamp(1.25 - (gl_Position.w - 1.0) * 0.28, 0.35, 1.2);
  vec3 blue = vec3(0.45, 0.61, 1.0), star = vec3(1.0, 0.92, 0.72), red = vec3(1.0, 0.24, 0.09);
  vec3 color = mix(blue, star, max(free * tests, front * 0.85));
  color = mix(color, red, broken * bad);
  float lit = max(0.0, dark) + reached * 0.46 * min(1.0, 1.0 + dark) + front * 0.8 + free * tests * 0.55 + heat * tests * 1.1;
  lit = mix(lit, 1.15, broken * bad);
  tint = vec4(color, lit * near);
  glow = max(front, max(heat * tests, broken * bad));
  gl_PointSize = size * (1.0 + free * tests * 0.5 + front * 0.9 + heat * tests * 0.8 + broken * bad * 1.1) / gl_Position.w;
}`;
const POINT = `
precision mediump float; varying vec4 tint; varying float glow;
void main() {
  float r = length(gl_PointCoord - 0.5) * 2.0;
  if (r > 1.0) discard;
  float core = smoothstep(0.42, 0.26, r), halo = pow(1.0 - r, 2.2) * (0.26 + glow * 0.5);
  gl_FragColor = vec4(tint.rgb * tint.a * (core + halo), 1.0);
}`;
const LINE = `
precision mediump float; varying vec4 tint; varying float glow; uniform float weight;
void main() { gl_FragColor = vec4(tint.rgb * tint.a * weight, 1.0); }`;
// A ribbon, a moving run, or any other shape whose color the program gives.
const PLAIN_VERTEX = `
attribute vec2 at; attribute vec4 color; attribute float side, size; varying vec4 tint; varying float across;
void main() { gl_Position = vec4(at, 0.0, 1.0); tint = color; across = side; gl_PointSize = size; }`;
const RIBBON = `
precision mediump float; varying vec4 tint; varying float across;
void main() { float a = abs(across); gl_FragColor = vec4(tint.rgb * tint.a * (smoothstep(0.34, 0.2, a) + pow(1.0 - a, 2.0) * 0.45), 1.0); }`;

function program(gl: WebGLRenderingContext, vertex: string, fragment: string) {
  const made = gl.createProgram()!;
  for (const [type, text] of [[gl.VERTEX_SHADER, vertex], [gl.FRAGMENT_SHADER, fragment]] as const) {
    const shader = gl.createShader(type)!;
    gl.shaderSource(shader, text);
    gl.compileShader(shader);
    if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(shader) ?? "shader");
    gl.attachShader(made, shader);
  }
  gl.linkProgram(made);
  return made;
}

/** Runs of the model in which nothing fails. Each starts again when it ends. */
class Runs {
  readonly heat: Float32Array<ArrayBuffer>;
  readonly walkers: { from: number; to: number; t: number; speed: number }[];
  tests = 0;
  private seen = new Set<number>([0]);
  private next: number[][];

  constructor(count: number, edges: Uint16Array, quiet: Uint8Array, kinds: Uint8Array) {
    this.heat = new Float32Array(count);
    this.next = Array.from({ length: count }, () => []);
    for (let i = 0; i < quiet.length; i++) {
      if (quiet[i] && kinds[edges[2 * i]] & 1) this.next[edges[2 * i]].push(edges[2 * i + 1]);
    }
    this.walkers = Array.from({ length: 34 }, () => ({ from: 0, to: 0, t: Math.random(), speed: 1.6 + Math.random() * 1.8 }));
  }

  get coverage() { return this.seen.size; }

  private step(node: number) {
    const choices = this.next[node];
    return choices.length ? choices[Math.floor(Math.random() * choices.length)] : -1;
  }

  /** Move the runs that can be seen, and do more that cannot. */
  move(seconds: number) {
    for (let i = 0; i < this.heat.length; i++) this.heat[i] *= Math.exp(-seconds * 1.5);
    for (const walker of this.walkers) {
      walker.t += seconds * walker.speed;
      if (walker.t < 1) continue;
      walker.t = 0;
      walker.from = walker.to;
      this.heat[walker.from] = 1;
      this.seen.add(walker.from);
      const to = this.step(walker.from);
      if (to < 0) { this.tests++; walker.from = walker.to = 0; } else walker.to = to;
    }
    for (let k = 0; k < 3; k++) {
      let node = 0;
      while (node >= 0) { this.seen.add(node); node = this.step(node); }
      this.tests++;
    }
  }
}

const RED = [1, 0.3, 0.13], STAR = [1, 0.93, 0.76];

export function createSpace(canvas: HTMLCanvasElement, still: boolean) {
  const gl = canvas.getContext("webgl", { antialias: true, alpha: false, powerPreference: "low-power" });
  if (!gl) return null;
  const xyz = unpack(raw.xyz, Int16Array), depths = unpack(raw.depths, Uint8Array), kinds = unpack(raw.kinds, Uint8Array);
  const edges = unpack(raw.edges, Uint16Array), quiet = unpack(raw.quiet, Uint8Array);
  const count = raw.states;
  const places = Float32Array.from(xyz, (value) => value / 32767);
  const runs = new Runs(count, edges, quiet, kinds);
  const reachedBy = new Uint32Array(raw.depth + 2);
  for (const depth of depths) for (let i = depth; i < reachedBy.length; i++) reachedBy[i]++;

  const points = program(gl, VERTEX, POINT), lines = program(gl, VERTEX, LINE), plain = program(gl, PLAIN_VERTEX, RIBBON);
  const buffer = (data: ArrayBufferView<ArrayBuffer>, target: number = gl.ARRAY_BUFFER) => {
    const made = gl.createBuffer()!;
    gl.bindBuffer(target, made);
    gl.bufferData(target, data, gl.STATIC_DRAW);
    return made;
  };
  const at = buffer(places), depth = buffer(Float32Array.from(depths)), kind = buffer(Float32Array.from(kinds));
  const heat = buffer(runs.heat), index = buffer(edges, gl.ELEMENT_ARRAY_BUFFER), shapes = gl.createBuffer()!;
  const brightest = gl.getExtension("EXT_blend_minmax");
  let width = 0, height = 0, scale = 1;
  const camera = new Float32Array(16);

  function resize() {
    scale = Math.min(window.devicePixelRatio || 1, 2);
    width = canvas.clientWidth; height = canvas.clientHeight;
    canvas.width = Math.round(width * scale); canvas.height = Math.round(height * scale);
    gl!.viewport(0, 0, canvas.width, canvas.height);
  }

  const point = (i: number) => [places[3 * i], places[3 * i + 1], places[3 * i + 2]];
  /** A place on the run, between two of its states. */
  function along(run: number) {
    const i = Math.min(Math.floor(run), raw.path.length - 1), j = Math.min(i + 1, raw.path.length - 1), t = run - i;
    const a = point(raw.path[i]), b = point(raw.path[j]);
    return a.map((value, k) => value + (b[k] - value) * t);
  }

  function aim(view: View, time: number) {
    const sway = still ? 0 : Math.sin(time * 0.55) * 5;
    const a = ((view.pitch + sway) * Math.PI) / 180, b = ((view.yaw + (still ? 0 : Math.sin(time * 0.31) * 7)) * Math.PI) / 180;
    const [ca, sa, cb, sb] = [Math.cos(a), Math.sin(a), Math.cos(b), Math.sin(b)];
    // Turn around the long axis, and then around the upright axis.
    const turn = [[cb, sb * sa, sb * ca], [0, ca, -sa], [-sb, cb * sa, cb * ca]];
    const target = along(view.run).map((value) => value * view.follow);
    const shift = turn.map((row) => -(row[0] * target[0] + row[1] * target[1] + row[2] * target[2]));
    const far = 2.6, sx = (view.zoom * Math.min(height, width * 0.86)) / width, sy = (view.zoom * Math.min(height, width * 0.86)) / height;
    for (let col = 0; col < 3; col++) {
      const x = turn[0][col], y = turn[1][col], z = turn[2][col];
      const w = -z * 0.42;
      camera.set([x * sx * far + view.x * w, y * sy * far + view.y * w, z * 0.02, w], col * 4);
    }
    const w = far - shift[2] * 0.42;
    camera.set([shift[0] * sx * far + view.x * w, shift[1] * sy * far + view.y * w, 0, w], 12);
  }

  function project(p: number[]) {
    const out = [0, 1, 3].map((row) => camera[row] * p[0] + camera[4 + row] * p[1] + camera[8 + row] * p[2] + camera[12 + row]);
    return { x: out[0] / out[2], y: out[1] / out[2], w: out[2] };
  }

  function bind(shader: WebGLProgram, view: View) {
    gl!.useProgram(shader);
    gl!.uniformMatrix4fv(gl!.getUniformLocation(shader, "camera"), false, camera);
    for (const name of ["dark", "tests", "wave", "bad"] as const) gl!.uniform1f(gl!.getUniformLocation(shader, name), view[name]);
    gl!.uniform1f(gl!.getUniformLocation(shader, "calm"), view.wave > raw.depth + 3 ? 1 : 0);
    gl!.uniform1f(gl!.getUniformLocation(shader, "size"), (view.zoom * Math.min(height, width * 0.86) * scale) / 38);
    for (const [name, data, size] of [["at", at, 3], ["depth", depth, 1], ["kind", kind, 1], ["heat", heat, 1]] as const) {
      const place = gl!.getAttribLocation(shader, name);
      if (place < 0) continue;
      gl!.bindBuffer(gl!.ARRAY_BUFFER, data);
      gl!.enableVertexAttribArray(place);
      gl!.vertexAttribPointer(place, size, gl!.FLOAT, false, 0, 0);
    }
  }

  /** x, y, red, green, blue, strength, side, size */
  function drawShapes(data: number[], mode: number) {
    gl!.useProgram(plain);
    gl!.bindBuffer(gl!.ARRAY_BUFFER, shapes);
    gl!.bufferData(gl!.ARRAY_BUFFER, new Float32Array(data), gl!.DYNAMIC_DRAW);
    for (const [name, size, offset] of [["at", 2, 0], ["color", 4, 8], ["side", 1, 24], ["size", 1, 28]] as const) {
      const place = gl!.getAttribLocation(plain, name);
      if (place < 0) continue;
      gl!.enableVertexAttribArray(place);
      gl!.vertexAttribPointer(place, size, gl!.FLOAT, false, 32, offset);
    }
    gl!.drawArrays(mode, 0, data.length / 8);
  }

  function ribbon(data: number[], a: number[], b: number[], thick: number, color: number[], strength: number) {
    const p = project(a), q = project(b);
    const dx = (q.x - p.x) * width, dy = (q.y - p.y) * height, long = Math.hypot(dx, dy) || 1;
    const nx = ((-dy / long) * thick) / width, ny = ((dx / long) * thick) / height;
    const corner = (c: { x: number; y: number }, side: number) => [c.x + nx * side, c.y + ny * side, ...color, strength, side, 1];
    for (const [c, side] of [[p, -1], [p, 1], [q, -1], [q, -1], [p, 1], [q, 1]] as const) data.push(...corner(c, side));
  }

  function draw(view: View, time: number, seconds: number): Report {
    if (canvas.clientWidth !== width || canvas.clientHeight !== height) resize();
    if (view.tests > 0.02 && !still) runs.move(Math.min(seconds, 0.05));
    if (still && view.tests > 0.02 && runs.tests < 4000) for (let i = 0; i < 200; i++) runs.move(0.02);
    aim(view, time);
    gl!.clearColor(0.0275, 0.0627, 0.1333, 1);
    gl!.clear(gl!.COLOR_BUFFER_BIT);
    gl!.enable(gl!.BLEND);
    gl!.blendFunc(gl!.ONE, gl!.ONE);
    gl!.bindBuffer(gl!.ARRAY_BUFFER, heat);
    gl!.bufferData(gl!.ARRAY_BUFFER, runs.heat, gl!.DYNAMIC_DRAW);
    bind(lines, view);
    gl!.uniform1f(gl!.getUniformLocation(lines, "weight"), scale > 1.4 ? 0.62 : 0.5);
    gl!.bindBuffer(gl!.ELEMENT_ARRAY_BUFFER, index);
    gl!.drawElements(gl!.LINES, edges.length, gl!.UNSIGNED_SHORT, 0);
    bind(points, view);
    gl!.drawArrays(gl!.POINTS, 0, count);

    const data: number[] = [];
    const unit = (view.zoom * Math.min(height, width * 0.86)) / 900;
    if (view.tests > 0.02 && !still) {
      for (const walker of runs.walkers) {
        const a = point(walker.from), b = point(walker.to);
        const head = a.map((value, i) => value + (b[i] - value) * walker.t);
        const tail = a.map((value, i) => value + (b[i] - value) * Math.max(0, walker.t - 0.55));
        ribbon(data, tail, head, 5 * unit + 1.5, STAR, view.tests * 0.95);
      }
    }
    for (let i = 0; i < Math.min(view.run, raw.path.length - 1); i++) {
      ribbon(data, point(raw.path[i]), along(Math.min(i + 1, view.run)), 11 * unit + 4, RED, 1);
    }
    if (data.length) {
      // The pieces of a ribbon overlap, and must not add up.
      if (brightest) gl!.blendEquation(brightest.MAX_EXT);
      drawShapes(data, gl!.TRIANGLES);
      gl!.blendEquation(gl!.FUNC_ADD);
    }
    const reached = Math.max(0, Math.min(raw.depth, Math.floor(view.wave)));
    return {
      tests: runs.tests, seen: runs.coverage,
      visited: view.wave < 0 ? 0 : reachedBy[reached],
      broken: view.wave < 12 ? 0 : raw.bad,
    };
  }

  resize();
  return { draw, project: (run: number) => project(along(run)), dispose: () => gl.getExtension("WEBGL_lose_context")?.loseContext() };
}
