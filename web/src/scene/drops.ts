/** 粒子效果：喷雾、CO₂、洒水、门口冷风。位置在着色器中计算，每帧只更新时间 */
import * as THREE from 'three'

export interface DropsLook {
  count: number; color: string; size: number                     // 粒子尺寸 m
  box: [number, number, number]                                  // 发射范围
  speed: [number, number, number]                                // 速度 m/s
  spread: number; fall: number                                   // 初速度离散程度；向下加速度
  life: number; alpha: number
}

const vertex = /* glsl */`
  attribute vec4 seed;
  uniform float time, amount, size, zoom, life, spread, fall;
  uniform vec3 box, speed;
  varying float shade;
  void main() {
    float age = fract(seed.w + time / life), s = age * life;
    vec3 v = speed + (fract(seed.yzx * 7.31) - 0.5) * spread;
    vec3 p = (seed.xyz - 0.5) * box + v * s;
    p.y -= 0.5 * fall * s * s;
    p.xz += 0.09 * vec2(sin(s * 2.1 + seed.x * 40.0), cos(s * 1.7 + seed.y * 40.0)) * age;
    vec4 at = modelViewMatrix * vec4(p, 1.0);
    shade = smoothstep(0.0, 0.12, age) * (1.0 - smoothstep(0.65, 1.0, age)) * step(fract(seed.x * 13.7), amount);
    gl_Position = projectionMatrix * at;
    gl_PointSize = max(1.5, size * (0.6 + seed.z * 0.8) * zoom / -at.z);
  }`
const fragment = /* glsl */`
  uniform vec3 color;
  uniform float alpha;
  varying float shade;
  void main() {
    float r = length(gl_PointCoord - 0.5) * 2.0;
    float a = shade * alpha * (1.0 - smoothstep(0.35, 1.0, r));
    if (a < 0.01) discard;
    gl_FragColor = vec4(color, a);
    #include <colorspace_fragment>
  }`

export class Drops extends THREE.Points<THREE.BufferGeometry, THREE.ShaderMaterial> {
  constructor(l: DropsLook) {
    const seed = Float32Array.from({ length: l.count * 4 }, Math.random)
    const geo = new THREE.BufferGeometry()
    geo.setAttribute('seed', new THREE.BufferAttribute(seed, 4))
    geo.setAttribute('position', new THREE.BufferAttribute(new Float32Array(l.count * 3), 3))
    super(geo, new THREE.ShaderMaterial({
      vertexShader: vertex, fragmentShader: fragment, transparent: true, depthWrite: false,
      uniforms: {
        time: { value: 0 }, amount: { value: 0 }, zoom: { value: 1 }, size: { value: l.size }, life: { value: l.life }, alpha: { value: l.alpha },
        spread: { value: l.spread }, fall: { value: l.fall }, color: { value: new THREE.Color(l.color) },
        box: { value: new THREE.Vector3(...l.box) }, speed: { value: new THREE.Vector3(...l.speed) },
      },
    }))
    this.frustumCulled = false
    this.visible = false
  }

  /** amount：密度 0～1；zoom：距镜头 1 m 处的比例尺 */
  tick(amount: number, dt: number, zoom: number) {
    this.visible = amount > 0.01
    const u = this.material.uniforms
    u.amount.value = amount
    u.zoom.value = zoom
    u.time.value += dt
  }
}
