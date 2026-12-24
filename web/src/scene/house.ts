/** 棚体：地面、底板、骨架、薄膜、种植床、充电桩，均为静态对象 */
import * as THREE from 'three'
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js'
import { EAVE, profile } from '../lib/arch'
import { Batch, BED, flat, L, many, paint, pipe, std, type Materials, ZONES, zoneX } from './kit'

export const SLAB = { y: 0.34, z: 0.5, d: 10.6 }                 // 底板的厚度、中心与宽度，前侧外延以便显示颜色

class Arch extends THREE.Curve<THREE.Vector3> {
  constructor() { super() }
  getPoint(k: number, v = new THREE.Vector3()) { const [z, y] = profile(k); return v.set(0, y, z) }
}

/** 弯曲薄膜，覆盖骨架 a 至 b 段 */
function sheet(a: number, b: number) {
  const n = 40, pos: number[] = [], idx: number[] = []
  for (let i = 0; i <= n; i++) {
    const [z, y] = profile(a + (b - a) * i / n)
    pos.push(0, y * 1.012, z * 1.012, L, y * 1.012, z * 1.012)
    if (i < n) idx.push(i * 2, i * 2 + 1, i * 2 + 2, i * 2 + 1, i * 2 + 3, i * 2 + 2)
  }
  const g = new THREE.BufferGeometry()
  g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3))
  g.setIndex(idx)
  g.computeVertexNormals()
  return g
}

const R = 60                                                     // 地面尺寸，边缘与天空融合
/** 地面：靠近大棚处较浅，向外渐隐。不使用纹理，避免斜视时出现摩尔纹 */
function field() {
  const n = 1024, k = n / (R * 2)
  return paint(n, n, g => {
    g.fillStyle = '#d6d3c9'
    g.fillRect(0, 0, n, n)
    const yard = (grow: number, color: string) => {
      g.fillStyle = color
      g.beginPath()
      g.roundRect(n / 2 - (L / 2 + 4.5 + grow) * k, n / 2 - (7 + grow) * k, (L + 9 + grow * 2) * k, (15.5 + grow * 2) * k, 4 * k)
      g.fill()
    }
    for (let i = 6; i >= 0; i--) yard(i * 0.3, 'rgba(232,229,221,.42)')
    g.shadowColor = 'rgba(58,48,62,.62)'                         // 底板四周的接触阴影
    g.shadowBlur = 1.5 * k
    g.fillRect(n / 2 - L / 2 * k, n / 2 + (SLAB.z - SLAB.d / 2) * k, L * k, SLAB.d * k)
    g.shadowColor = 'transparent'
    g.globalCompositeOperation = 'destination-in'
    const fade = g.createRadialGradient(n / 2, n / 2, 0, n / 2, n / 2, n / 2)
    fade.addColorStop(0, '#000'); fade.addColorStop(0.42, '#000'); fade.addColorStop(0.72, 'rgba(0,0,0,.45)'); fade.addColorStop(1, 'rgba(0,0,0,0)')
    g.fillStyle = fade
    g.fillRect(0, 0, n, n)
  })
}

/** 薄膜：正视透明，斜视偏白 */
function makeFilm(opacity: number) {
  const m = new THREE.MeshPhysicalMaterial({ color: '#f7fbfd', transparent: true, opacity, roughness: 0.16, clearcoat: 0.7, side: THREE.DoubleSide, depthWrite: false })
  m.onBeforeCompile = s => {
    s.fragmentShader = s.fragmentShader.replace('#include <opaque_fragment>',
      'diffuseColor.a *= mix(0.55, 2.6, pow(1.0 - abs(dot(normal, normalize(vViewPosition))), 2.2));\n#include <opaque_fragment>')
  }
  return m
}

/** 百叶罩：传感器外部的防辐射罩 */
export function shield(b: Batch, mat: THREE.Material, x: number, y: number, z: number, s = 1) {
  for (let i = 0; i < 5; i++) b.add(new THREE.CylinderGeometry((i === 4 ? 0.065 : 0.085) * s, 0.1 * s, 0.022 * s, 20), mat, x, y + i * 0.038 * s, z)
}

export const SENSOR = { x: 1.9, y: 1.55, z: -1.02 }              // 固定传感器相对分区中心的位置

/** closed：四面覆膜，用于内部视角。返回地面材质，供夜间调暗 */
export function buildHouse(scene: THREE.Object3D, m: Materials, closed: boolean) {
  const soil = std('#ffffff', { roughness: 1, transparent: true, map: field() }), ground = new THREE.Mesh(flat(R * 2, R * 2), soil)
  ground.position.set(L / 2, -SLAB.y, 0)
  ground.receiveShadow = true
  scene.add(ground)

  const b = new Batch()
  for (const k of [EAVE, 0.31, 0.5, 0.69, 1 - EAVE]) { const [z, y] = profile(k); b.add(pipe(0.026, L), m.steel, L / 2, y, z) }
  for (const z of [-1.15, 1.15]) b.add(new THREE.BoxGeometry(0.09, 2.45, 0.09), m.white, 0, 1.22, z)          // 大门门框
  b.add(new THREE.BoxGeometry(0.09, 0.09, 2.39), m.white, 0, 2.45, 0)
  b.add(new RoundedBoxGeometry(0.32, 1.0, 0.4, 3, 0.05), m.dark, 0.42, 0.5, -0.86)                          // 充电桩
  b.add(new THREE.BoxGeometry(0.33, 0.07, 0.41), m.gold, 0.42, 0.8, -0.86)
  for (let i = 0; i < 4; i++) b.add(new RoundedBoxGeometry(1.0, 0.08, 1.9, 2, 0.03), m.white, -1.1 - i * 1.35, -SLAB.y + 0.02, 0)    // 门口石板路

  for (let i = 0; i < ZONES; i++) {
    const x = zoneX(i)
    for (const z of [-BED.z, BED.z]) {
      b.add(new THREE.BoxGeometry(BED.len - 0.3, 0.1, BED.w - 0.3), m.dark, x, 0.05, z)
      b.add(new RoundedBoxGeometry(BED.len, BED.h - 0.09, BED.w, 3, 0.05), m.white, x, (BED.h + 0.09) / 2, z)
    }
    b.add(new THREE.CylinderGeometry(0.022, 0.022, SENSOR.y - 0.04, 10), m.steel, x + SENSOR.x, SENSOR.y / 2, SENSOR.z)
    b.add(new RoundedBoxGeometry(0.2, 0.26, 0.11, 2, 0.02), m.white, x + SENSOR.x, 1.2, SENSOR.z + 0.06)
    shield(b, m.white, x + SENSOR.x, SENSOR.y - 0.08, SENSOR.z, 1.15)
  }

  // 棚外设施：供水箱与 CO₂ 气瓶
  const back = L + 1.9
  b.add(new THREE.CylinderGeometry(0.95, 0.95, 1.9, 40), m.white, back, 0.95 - SLAB.y, -2.6)
  for (const y of [0.3, 0.95, 1.6]) b.add(new THREE.TorusGeometry(0.955, 0.025, 8, 48).rotateX(Math.PI / 2), m.steel, back, y - SLAB.y, -2.6)
  b.add(new THREE.CylinderGeometry(0.3, 0.3, 0.08, 24), m.steel, back, 1.94 - SLAB.y, -2.6)
  b.add(pipe(0.05, 1.6), m.steel, L + 0.6, 0.1, -2.6)
  for (const z of [-0.5, -0.1, 0.3]) {
    b.add(new THREE.CapsuleGeometry(0.16, 1.1, 6, 20), m.gold, back - 0.3, 0.72 - SLAB.y, z)
    b.add(new THREE.CylinderGeometry(0.05, 0.05, 0.14, 12), m.steel, back - 0.3, 1.5 - SLAB.y, z)
  }
  b.into(scene)

  scene.add(many(new THREE.TubeGeometry(new Arch(), 56, 0.045, 8), m.steel, Array.from({ length: L / 2 + 1 }, (_, i) => [i * 2, 0, 0])))
  scene.add(many(flat(0.62, 0.05), std('#ffffff', { roughness: 0.9 }), Array.from({ length: L / 1.6 }, (_, i) => [0.8 + i * 1.6, 0.012, 0]), false))

  const film = makeFilm(0.24)
  const end = new THREE.Shape(Array.from({ length: 41 }, (_, i) => new THREE.Vector2(...profile(i / 40))))
  const wall = new THREE.Mesh(new THREE.ShapeGeometry(end).rotateY(Math.PI / 2), film)
  wall.position.x = L
  scene.add(new THREE.Mesh(sheet(EAVE, closed ? 1 : 0.6), film), wall)      // 默认不绘制靠近镜头一侧的薄膜，以便观察内部
  return soil
}
