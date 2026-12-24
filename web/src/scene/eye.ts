/** 镜头控制：避开四周面板取景，视角平滑切换，跟随小车 */
import * as THREE from 'three'
import { OrbitControls } from 'three/addons/controls/OrbitControls.js'
import { TOP } from '../lib/arch'
import { SLAB } from './house'
import { L, zoneX } from './kit'
import { Follow } from './motion'

export type View = 'all' | 'zone' | 'car' | 'inside'              // inside：登录页背景视角，由通道向内
/** 四周被面板遮挡的像素数 */
export interface Pad { top: number; bottom: number; left: number }

const FLY = 1100                                                 // 视角切换时长 ms
const turn = (side: number, up: number) => new THREE.Vector3().setFromSphericalCoords(1, Math.PI / 2 - up, side)
const box = (x0: number, y0: number, z0: number, x1: number, y1: number, z1: number) =>
  new THREE.Box3(new THREE.Vector3(x0, y0, z0), new THREE.Vector3(x1, y1, z1))

export class Eye {
  readonly camera = new THREE.PerspectiveCamera(30, 1, 0.3, 260)
  readonly controls: OrbitControls
  private w = 0
  private h = 0
  private view: View = 'all'
  private zone = 1
  private fly: { from: THREE.Vector3[]; to: THREE.Vector3[]; at: number } | null = null
  private held = false                                           // 用户手动旋转后，窗口尺寸变化时不重置视角
  private shift = [new Follow(0, 0.55), new Follow(0, 0.55)]     // 画面中心向右、向下的偏移 px

  constructor(el: HTMLElement, public pad: Pad, private o: { phone: boolean; calm: boolean }, private carX: () => number) {
    const c = this.controls = new OrbitControls(this.camera, el)
    Object.assign(c, { enableDamping: !o.calm, dampingFactor: 0.07, enablePan: false, rotateSpeed: 0.6, minDistance: 3.5, maxPolarAngle: 1.52 })
    el.style.touchAction = o.phone ? 'pan-y' : 'none'            // 手机端纵向滑动保留为页面滚动
  }

  /** 用户操作时中止视角切换 */
  hold() {
    this.fly = null
    this.held = true
  }

  resize(w: number, h: number) {
    Object.assign(this, { w, h })
    this.camera.aspect = w / h
    this.center(0)
    if (!this.held) this.look(this.view, this.zone, true)
  }

  setPad(pad: Pad) {
    this.pad = pad
    if (!this.held) this.look(this.view, this.zone)
  }

  /** dt 为 0 时直接到位 */
  private center(dt: number) {
    const to = [this.pad.left / 2, (this.pad.top - this.pad.bottom) / 2]
    const [x, y] = this.shift.map((s, i) => (dt ? s.step(to[i], dt) : s.jump(to[i])))
    this.camera.setViewOffset(this.w, this.h, -x, -y, this.w, this.h)
  }

  /** 由 dir 方向观察时，使 b 完整落入未遮挡区域所需的距离 */
  private fit(b: THREE.Box3, centre: THREE.Vector3, dir: THREE.Vector3) {
    const c = new THREE.PerspectiveCamera(this.camera.fov, this.camera.aspect), p = new THREE.Vector3()
    const wide = 1 - this.pad.left / this.w, high = 1 - (this.pad.top + this.pad.bottom) / this.h
    const corners = [0, 1, 2, 3, 4, 5, 6, 7].map(i => new THREE.Vector3(i & 1 ? b.max.x : b.min.x, i & 2 ? b.max.y : b.min.y, i & 4 ? b.max.z : b.min.z))
    let d = 4
    for (; d < 110; d *= 1.02) {
      c.position.copy(centre).addScaledVector(dir, d)
      c.lookAt(centre)
      c.updateMatrixWorld()
      if (corners.every(q => { p.copy(q).project(c); return p.z < 1 && Math.abs(p.x) < wide * 0.95 && Math.abs(p.y) < high * 0.97 })) break
    }
    return d
  }

  look(view: View, zone: number, now = false) {
    Object.assign(this, { view, zone, held: false })
    if (!this.w) return
    const tall = this.camera.aspect < 1.25
    this.camera.fov = view === 'inside' ? (tall ? 62 : 46) : 30
    if (view === 'inside') return
    let centre: THREE.Vector3, dir: THREE.Vector3, b: THREE.Box3
    if (view === 'car') {                                        // 内部视角，避免拱架与门遮挡
      const x = this.carX() + 0.3
      centre = new THREE.Vector3(x, 0.95, 0)
      dir = new THREE.Vector3(2.9, 1.15, 2.1).normalize()
      b = box(x - 1.1, 0, -0.9, x + 1.1, 2, 0.9)
    } else if (view === 'zone') {
      const x = zoneX(zone - 1)
      centre = new THREE.Vector3(x, 1.5, 0)
      dir = turn(-0.34, 0.3)
      b = box(x - 4, 0, -4, x + 4, 4.3, 4.5)
    } else {
      centre = new THREE.Vector3(L / 2, 1.1, 0)
      dir = tall ? turn(-0.95, 0.5) : turn(-0.5, 0.36)
      b = box(-0.2, -SLAB.y, -4.5, L + 0.4, TOP + 0.7, SLAB.d / 2 + SLAB.z)
    }
    const d = this.fit(b, centre, dir), to = [centre.clone().addScaledVector(dir, d), centre]
    this.controls.maxDistance = Math.max(60, d * 1.3)
    this.fly = now || this.o.calm ? null : { from: [this.camera.position.clone(), this.controls.target.clone()], to, at: performance.now() }
    if (this.fly) return
    this.camera.position.copy(to[0])
    this.controls.target.copy(to[1])
    this.controls.update()
  }

  /** moved：小车该帧的位移 */
  tick(now: number, dt: number, moved: number) {
    const { camera, controls } = this
    this.center(this.o.calm ? 0 : dt)
    if (this.view === 'inside') {
      camera.position.set(1.7 + (this.o.calm ? 0 : 0.8 * Math.sin(now / 16000)), 1.72, 0)
      return camera.lookAt(L, 0.9, 0)
    }
    if (this.view === 'car') {
      for (const v of this.fly ? [...this.fly.from, ...this.fly.to] : [camera.position, controls.target]) v.x += moved
    }
    if (this.fly) {
      const k = Math.min(1, (now - this.fly.at) / FLY), e = k * k * k * (k * (6 * k - 15) + 10)
      camera.position.lerpVectors(this.fly.from[0], this.fly.to[0], e)
      controls.target.lerpVectors(this.fly.from[1], this.fly.to[1], e)
      if (k === 1) this.fly = null
    }
    controls.update()
  }
}
