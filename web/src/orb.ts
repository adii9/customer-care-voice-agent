import {
  AdditiveBlending, BufferAttribute, BufferGeometry, Clock, Color, IcosahedronGeometry, Mesh, PerspectiveCamera,
  Points, Scene, ShaderMaterial, WebGLRenderer,
} from 'three';

/** Who is making sound right now. Drives colour and motion of the orb. */
export type OrbMode = 'idle' | 'connecting' | 'listening' | 'speaking' | 'thinking' | 'ended';

const NOISE = /* glsl */ `
vec3 mod289(vec3 x){return x-floor(x*(1./289.))*289.;}
vec4 mod289(vec4 x){return x-floor(x*(1./289.))*289.;}
vec4 permute(vec4 x){return mod289(((x*34.)+1.)*x);}
vec4 taylorInvSqrt(vec4 r){return 1.79284291400159-.85373472095314*r;}
float snoise(vec3 v){
  const vec2 C=vec2(1./6.,1./3.);const vec4 D=vec4(0.,.5,1.,2.);
  vec3 i=floor(v+dot(v,C.yyy));vec3 x0=v-i+dot(i,C.xxx);
  vec3 g=step(x0.yzx,x0.xyz);vec3 l=1.-g;vec3 i1=min(g.xyz,l.zxy);vec3 i2=max(g.xyz,l.zxy);
  vec3 x1=x0-i1+C.xxx;vec3 x2=x0-i2+C.yyy;vec3 x3=x0-D.yyy;
  i=mod289(i);
  vec4 p=permute(permute(permute(i.z+vec4(0.,i1.z,i2.z,1.))+i.y+vec4(0.,i1.y,i2.y,1.))+i.x+vec4(0.,i1.x,i2.x,1.));
  float n_=.142857142857;vec3 ns=n_*D.wyz-D.xzx;
  vec4 j=p-49.*floor(p*ns.z*ns.z);vec4 x_=floor(j*ns.z);vec4 y_=floor(j-7.*x_);
  vec4 x=x_*ns.x+ns.yyyy;vec4 y=y_*ns.x+ns.yyyy;vec4 h=1.-abs(x)-abs(y);
  vec4 b0=vec4(x.xy,y.xy);vec4 b1=vec4(x.zw,y.zw);
  vec4 s0=floor(b0)*2.+1.;vec4 s1=floor(b1)*2.+1.;vec4 sh=-step(h,vec4(0.));
  vec4 a0=b0.xzyw+s0.xzyw*sh.xxyy;vec4 a1=b1.xzyw+s1.xzyw*sh.zzww;
  vec3 p0=vec3(a0.xy,h.x);vec3 p1=vec3(a0.zw,h.y);vec3 p2=vec3(a1.xy,h.z);vec3 p3=vec3(a1.zw,h.w);
  vec4 norm=taylorInvSqrt(vec4(dot(p0,p0),dot(p1,p1),dot(p2,p2),dot(p3,p3)));
  p0*=norm.x;p1*=norm.y;p2*=norm.z;p3*=norm.w;
  vec4 m=max(.6-vec4(dot(x0,x0),dot(x1,x1),dot(x2,x2),dot(x3,x3)),0.);m=m*m;
  return 42.*dot(m*m,vec4(dot(p0,x0),dot(p1,x1),dot(p2,x2),dot(p3,x3)));
}`;

const orbVertex = /* glsl */ `
uniform float uTime; uniform float uLevel; uniform float uCalm;
varying vec3 vNormal; varying vec3 vView; varying float vDisp;
${NOISE}
void main(){
  float slow = snoise(normal * 1.2 + uTime * 0.25);
  float fast = snoise(normal * 3.2 + uTime * (0.6 + uLevel * 1.8));
  float d = slow * (0.035 + uCalm * 0.025) + fast * uLevel * 0.28;
  vDisp = d;
  vec3 p = position + normal * d;
  vec4 mv = modelViewMatrix * vec4(p, 1.0);
  vNormal = normalize(normalMatrix * normal);
  vView = normalize(-mv.xyz);
  gl_Position = projectionMatrix * mv;
}`;

const orbFragment = /* glsl */ `
uniform vec3 uColorA; uniform vec3 uColorB; uniform float uLevel; uniform float uDim;
varying vec3 vNormal; varying vec3 vView; varying float vDisp;
void main(){
  float fres = pow(1.0 - max(dot(vNormal, vView), 0.0), 2.2);
  vec3 base = mix(uColorA, uColorB, clamp(vDisp * 3.0 + 0.5, 0.0, 1.0));
  float key = pow(max(dot(vNormal, normalize(vec3(-0.4, 0.6, 0.7))), 0.0), 3.0);
  vec3 col = base * (0.45 + 0.7 * uLevel) + uColorB * key * 0.35 + mix(uColorB, vec3(1.0), 0.35) * fres * (0.9 + uLevel);
  gl_FragColor = vec4(col * uDim, (0.55 + fres * 0.45) * uDim);
}`;

const haloVertex = /* glsl */ `
uniform float uTime; uniform float uLevel; attribute float aSeed; varying float vA;
void main(){
  vec3 p = position;
  float a = atan(p.z, p.x) + uTime * (0.08 + aSeed * 0.12);
  float r = length(p.xz) * (1.0 + uLevel * 0.25 * sin(uTime * 3.0 + aSeed * 20.0));
  p.x = cos(a) * r; p.z = sin(a) * r;
  p.y += sin(uTime * 0.7 + aSeed * 12.0) * 0.06;
  vec4 mv = modelViewMatrix * vec4(p, 1.0);
  gl_PointSize = (1.5 + aSeed * 2.5 + uLevel * 3.0) * (6.0 / -mv.z);
  vA = 0.25 + aSeed * 0.55;
  gl_Position = projectionMatrix * mv;
}`;

const haloFragment = /* glsl */ `
uniform vec3 uColor; uniform float uDim; varying float vA;
void main(){
  float d = length(gl_PointCoord - 0.5);
  float a = smoothstep(0.5, 0.0, d) * vA * uDim;
  gl_FragColor = vec4(uColor * a, a);
}`;

const PALETTE: Record<OrbMode, [string, string, number]> = {
  // [deep colour, highlight colour, brightness]
  idle: ['#0a2a5c', '#3f8cff', 0.85],
  connecting: ['#1b2a6b', '#7aa7ff', 0.9],
  listening: ['#063a3a', '#2fe0c0', 1],
  speaking: ['#0b2f7a', '#5aa9ff', 1],
  thinking: ['#2a1d66', '#a58bff', 0.95],
  ended: ['#1a1f2b', '#5d6b85', 0.6],
};

/** Voice-reactive orb. Feed it audio levels via the analysers, set the mode, it does the rest. */
export class VoiceOrb {
  private renderer: WebGLRenderer;
  private scene = new Scene();
  private camera = new PerspectiveCamera(35, 1, 0.1, 50);
  private orb: Mesh<IcosahedronGeometry, ShaderMaterial>;
  private halo: Points<BufferGeometry, ShaderMaterial>;
  private clock = new Clock();
  private mode: OrbMode = 'idle';
  private level = 0;
  private pulse = 0;
  private colA = new Color(PALETTE.idle[0]);
  private colB = new Color(PALETTE.idle[1]);
  private dim = PALETTE.idle[2];
  private analysers: { node: AnalyserNode; role: 'bot' | 'user'; buf: Uint8Array<ArrayBuffer> }[] = [];
  private ctx: AudioContext | null = null;
  private reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;
  private raf = 0;
  /** Called every frame with who is louder, so the page can mirror it in text. */
  onActivity?: (who: 'bot' | 'user' | null) => void;
  private lastWho: 'bot' | 'user' | null = null;

  constructor(private host: HTMLElement) {
    this.renderer = new WebGLRenderer({ antialias: true, alpha: true, powerPreference: 'low-power' });
    this.renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
    this.renderer.setClearColor(0x000000, 0);
    host.append(this.renderer.domElement);
    this.camera.position.set(0, 0, 5.2);

    const uniforms = {
      uTime: { value: 0 }, uLevel: { value: 0 }, uCalm: { value: 1 }, uDim: { value: 1 },
      uColorA: { value: this.colA.clone() }, uColorB: { value: this.colB.clone() },
    };
    this.orb = new Mesh(new IcosahedronGeometry(1, 64), new ShaderMaterial({
      uniforms, vertexShader: orbVertex, fragmentShader: orbFragment, transparent: true, depthWrite: false,
      blending: AdditiveBlending,
    }));
    this.scene.add(this.orb);

    const n = 900;
    const pos = new Float32Array(n * 3);
    const seed = new Float32Array(n);
    for (let i = 0; i < n; i++) {
      const s = Math.random();
      const r = 1.35 + Math.pow(Math.random(), 2) * 0.9;
      const a = Math.random() * Math.PI * 2;
      pos.set([Math.cos(a) * r, (Math.random() - 0.5) * 0.18 * r, Math.sin(a) * r], i * 3);
      seed[i] = s;
    }
    const g = new BufferGeometry();
    g.setAttribute('position', new BufferAttribute(pos, 3));
    g.setAttribute('aSeed', new BufferAttribute(seed, 1));
    this.halo = new Points(g, new ShaderMaterial({
      uniforms: { uTime: uniforms.uTime, uLevel: uniforms.uLevel, uDim: uniforms.uDim, uColor: { value: this.colB.clone() } },
      vertexShader: haloVertex, fragmentShader: haloFragment, transparent: true, depthWrite: false, blending: AdditiveBlending,
    }));
    this.halo.rotation.x = 0.38;
    this.halo.rotation.z = -0.12;
    this.scene.add(this.halo);

    new ResizeObserver(() => this.resize()).observe(host);
    this.resize();
    document.addEventListener('visibilitychange', () => (document.hidden ? cancelAnimationFrame(this.raf) : this.loop()));
    this.loop();
  }

  setMode(mode: OrbMode) { this.mode = mode; }

  /** A one-off burst, e.g. when a typed reply arrives. */
  bump(amount = 0.6) { this.pulse = Math.max(this.pulse, amount); }

  /** Attach a live audio track. 'bot' is Lena, 'user' is the caller's microphone. */
  attach(stream: MediaStream, role: 'bot' | 'user') {
    try {
      this.ctx ??= new AudioContext();
      void this.ctx.resume();
      this.analysers = this.analysers.filter((a) => a.role !== role);
      const node = this.ctx.createAnalyser();
      node.fftSize = 512;
      node.smoothingTimeConstant = 0.6;
      this.ctx.createMediaStreamSource(stream).connect(node);
      this.analysers.push({ node, role, buf: new Uint8Array(node.fftSize) });
    } catch { /* visual only: a missing analyser must never break the call */ }
  }

  detachAll() { this.analysers = []; }

  private rms(a: { node: AnalyserNode; buf: Uint8Array<ArrayBuffer> }) {
    a.node.getByteTimeDomainData(a.buf);
    let sum = 0;
    for (const v of a.buf) { const x = (v - 128) / 128; sum += x * x; }
    return Math.sqrt(sum / a.buf.length);
  }

  private resize() {
    const { clientWidth: w, clientHeight: h } = this.host;
    if (!w || !h) return;
    this.renderer.setSize(w, h, false);
    this.camera.aspect = w / h;
    this.camera.fov = w / h < 1 ? 48 : 35;
    this.camera.updateProjectionMatrix();
  }

  private loop = () => {
    this.raf = requestAnimationFrame(this.loop);
    const dt = Math.min(this.clock.getDelta(), 0.05);
    const t = this.clock.elapsedTime;

    let bot = 0, user = 0;
    for (const a of this.analysers) {
      const v = Math.min(this.rms(a) * 4.5, 1);
      if (a.role === 'bot') bot = Math.max(bot, v); else user = Math.max(user, v);
    }
    const who = bot > 0.06 && bot >= user ? 'bot' : user > 0.08 ? 'user' : null;
    if (who !== this.lastWho) { this.lastWho = who; this.onActivity?.(who); }

    let mode = this.mode;
    if (mode === 'listening' && who === 'bot') mode = 'speaking';
    if (mode === 'connecting' || mode === 'thinking') this.pulse = Math.max(this.pulse, 0.18 + 0.12 * Math.sin(t * 4));
    const target = Math.max(bot, user * 0.8, this.pulse);
    this.level += (target - this.level) * (target > this.level ? 0.35 : 0.08);
    this.pulse *= Math.pow(0.25, dt);

    const [a, b, dim] = PALETTE[mode];
    const k = 1 - Math.pow(0.02, dt);
    this.colA.lerp(new Color(a), k);
    this.colB.lerp(new Color(b), k);
    this.dim += (dim - this.dim) * k;

    const u = this.orb.material.uniforms;
    const motion = this.reduced ? 0.25 : 1;
    u.uTime.value += dt * motion;
    u.uLevel.value = this.level * motion;
    u.uCalm.value = mode === 'idle' || mode === 'ended' ? 1 : 0.4;
    u.uDim.value = this.dim;
    (u.uColorA.value as Color).copy(this.colA);
    (u.uColorB.value as Color).copy(this.colB);
    (this.halo.material.uniforms.uColor.value as Color).copy(this.colB);

    const s = 1 + this.level * 0.12 + Math.sin(t * 1.1) * 0.015 * motion;
    this.orb.scale.setScalar(s);
    this.orb.rotation.y += dt * 0.12 * motion;
    this.halo.rotation.y += dt * 0.05 * motion;
    this.renderer.render(this.scene, this.camera);
  };
}

/** Quiet drifting particle field used as a page backdrop. */
export function backdrop(canvasHost: HTMLElement) {
  const renderer = new WebGLRenderer({ antialias: false, alpha: true, powerPreference: 'low-power' });
  renderer.setPixelRatio(Math.min(devicePixelRatio, 1.5));
  renderer.setClearColor(0x000000, 0);
  canvasHost.append(renderer.domElement);
  const scene = new Scene();
  const camera = new PerspectiveCamera(60, 1, 0.1, 100);
  camera.position.z = 10;
  const n = 1400;
  const pos = new Float32Array(n * 3);
  const seed = new Float32Array(n);
  for (let i = 0; i < n; i++) {
    pos.set([(Math.random() - 0.5) * 40, (Math.random() - 0.5) * 24, (Math.random() - 0.5) * 20], i * 3);
    seed[i] = Math.random();
  }
  const g = new BufferGeometry();
  g.setAttribute('position', new BufferAttribute(pos, 3));
  g.setAttribute('aSeed', new BufferAttribute(seed, 1));
  const mat = new ShaderMaterial({
    uniforms: { uTime: { value: 0 } },
    vertexShader: /* glsl */ `
      uniform float uTime; attribute float aSeed; varying float vA;
      void main(){
        vec3 p = position;
        p.y += sin(uTime * 0.15 + aSeed * 30.0) * 0.6;
        p.x += cos(uTime * 0.1 + aSeed * 20.0) * 0.6;
        vec4 mv = modelViewMatrix * vec4(p, 1.0);
        gl_PointSize = (1.0 + aSeed * 2.0) * (12.0 / -mv.z);
        vA = 0.15 + 0.35 * aSeed;
        gl_Position = projectionMatrix * mv;
      }`,
    fragmentShader: /* glsl */ `
      varying float vA;
      void main(){ float d = length(gl_PointCoord - 0.5); float a = smoothstep(0.5, 0.0, d) * vA;
        gl_FragColor = vec4(vec3(0.35, 0.6, 1.0) * a, a); }`,
    transparent: true, depthWrite: false, blending: AdditiveBlending,
  });
  const points = new Points(g, mat);
  scene.add(points);
  const resize = () => {
    renderer.setSize(innerWidth, innerHeight, false);
    camera.aspect = innerWidth / innerHeight;
    camera.updateProjectionMatrix();
  };
  addEventListener('resize', resize);
  resize();
  let mx = 0, my = 0;
  addEventListener('pointermove', (e) => { mx = e.clientX / innerWidth - 0.5; my = e.clientY / innerHeight - 0.5; });
  const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const clock = new Clock();
  const tick = () => {
    requestAnimationFrame(tick);
    if (document.hidden) return;
    const dt = Math.min(clock.getDelta(), 0.05);
    if (!reduced) mat.uniforms.uTime.value += dt;
    points.rotation.y += ((mx * 0.15) - points.rotation.y) * 0.03;
    points.rotation.x += ((my * 0.1) - points.rotation.x) * 0.03;
    renderer.render(scene, camera);
  };
  tick();
}

export function webglAvailable(): boolean {
  try { return !!document.createElement('canvas').getContext('webgl2'); } catch { return false; }
}
