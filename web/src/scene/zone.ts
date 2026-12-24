/** 分区状态显示：底板颜色、边框闪烁、通信中断遮罩、传感器指示灯 */
import * as THREE from 'three'
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js'
import { SENSOR, SLAB } from './house'
import { frame, LEN, paint, std, zoneX } from './kit'

const RING: Record<string, [edge: string, glow: string]> = { bad: ['#d4452b', '#ff5a3c'], mild: ['#d99a34', '#ffc05a'] }

export const makeStripes = () => paint(64, 64, g => {
  g.fillStyle = '#7d7984'
  g.fillRect(0, 0, 64, 64)
  g.strokeStyle = '#b3afb9'
  g.lineWidth = 11
  for (let i = -64; i <= 64; i += 32) { g.beginPath(); g.moveTo(i, 70); g.lineTo(i + 76, -6); g.stroke() }
})

/** 底板的水泥纹理与伸缩缝 */
export const makeConcrete = () => {
  const t = paint(512, 512, g => {
    g.fillStyle = '#f4f3f1'
    g.fillRect(0, 0, 512, 512)
    for (let i = 0; i < 5200; i++) {
      const v = 205 + Math.random() * 50, r = Math.random() * 5
      g.fillStyle = `rgba(${v},${v},${v},.16)`
      g.beginPath(); g.arc(Math.random() * 512, Math.random() * 512, r, 0, 7); g.fill()
    }
    g.fillStyle = 'rgba(90,96,100,.3)'
    g.fillRect(0, 0, 512, 2)
    g.fillRect(0, 0, 2, 512)
  })
  t.repeat.set(2, 2.65)                                          // 每块 4 m × 4 m
  return t
}

export class ZoneLook {
  private slab: THREE.MeshStandardMaterial
  private to = new THREE.Color()
  private edge = new THREE.MeshBasicMaterial({ transparent: true, toneMapped: false, depthWrite: false })
  private halo: THREE.PointsMaterial
  private alarm = new THREE.Group()
  private veil: THREE.Mesh
  private fresh = true
  private ringing = false

  constructor(scene: THREE.Object3D, i: number, stripes: THREE.Texture, halo: THREE.Texture, concrete: THREE.Texture) {
    const x = zoneX(i), w = LEN - 0.12
    this.slab = std('#ffffff', { roughness: 0.92, map: concrete })
    const slab = new THREE.Mesh(new RoundedBoxGeometry(w, SLAB.y, SLAB.d, 3, 0.05), this.slab)
    slab.position.set(x, -SLAB.y / 2, SLAB.z)
    slab.receiveShadow = true
    const ring = new THREE.Mesh(frame(w - 0.1, SLAB.d - 0.1, 0.26), this.edge)
    ring.position.set(x, 0.02, SLAB.z)
    const front = new THREE.Mesh(new THREE.PlaneGeometry(w - 0.1, SLAB.y - 0.06), this.edge)
    front.position.set(x, -SLAB.y / 2, SLAB.z + SLAB.d / 2 + 0.01)
    this.halo = new THREE.PointsMaterial({ map: halo, size: 3, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending })
    const spot = new THREE.Points(new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(x + SENSOR.x, SENSOR.y, SENSOR.z)]), this.halo)
    this.alarm.add(ring, front, spot)
    const skin = stripes.clone()
    skin.repeat.set(4, 1.5)
    this.veil = new THREE.Mesh(new RoundedBoxGeometry(LEN - 0.35, 2.5, 8.6, 2, 0.1), new THREE.MeshBasicMaterial({
      map: skin, transparent: true, opacity: 0.66, depthWrite: false, toneMapped: false,
    }))
    this.veil.position.set(x, 1.26, 0)
    scene.add(slab, this.alarm, this.veil)
  }

  set(color: string, ring: string | null, lost: boolean) {
    this.to.set(lost ? '#9b97a1' : color)
    this.ringing = !!ring
    if (ring) {
      this.edge.color.set(RING[ring][0])
      this.halo.color.set(RING[ring][1])
    }
    this.veil.visible = lost
  }

  tick(now: number, dt: number, night: number, calm: boolean) {
    this.slab.color.lerp(this.to, this.fresh || calm ? 1 : 1 - Math.exp(-dt * 3))
    this.fresh = false
    this.slab.emissive.copy(this.slab.color)
    this.slab.emissiveIntensity = 0.03 + 0.12 * night              // 保证夜间底板颜色可辨
    this.alarm.visible = this.ringing
    const k = calm ? 1 : 0.5 + 0.5 * Math.sin(now / 1000 * 5.6)   // 闪烁周期略小于 1 s
    this.edge.opacity = 0.2 + 0.8 * k
    this.halo.opacity = 0.25 + 0.75 * k
  }
}

/** 所选分区的底板描边 */
export function makeMarker() {
  const m = new THREE.Mesh(frame(LEN + 0.24, SLAB.d + 0.36, 0.13), new THREE.MeshBasicMaterial({ color: '#c8923a', toneMapped: false }))
  m.position.set(0, -SLAB.y + 0.015, SLAB.z)
  return m
}
/** 点击检测用的不可见网格 */
export function makeTarget(i: number) {
  const m = new THREE.Mesh(new THREE.BoxGeometry(LEN, 3.6, SLAB.d))
  m.position.set(zoneX(i), 1.5, SLAB.z)
  m.updateMatrixWorld()
  return m
}
