/** 总览页三维场景 */
import * as THREE from 'three'
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js'
import { TOP } from '../lib/arch'
import { type Sky, skyAt } from '../lib/sky'
import { wetColor } from '../lib/wet'
import type { CarState, State } from '../types'
import { Rover } from './car'
import { plantAll } from './crops'
import { Eye, type Pad, type View } from './eye'
import { Gear, makeTextures } from './gear'
import { buildHouse } from './house'
import { disposeTree, L, makeMaterials, ZONES, zoneX } from './kit'
import { Follow } from './motion'
import { makeConcrete, makeMarker, makeStripes, makeTarget, ZoneLook } from './zone'

export type { Pad, View } from './eye'
export interface SceneOptions {
  phone: boolean                                                 // 性能设置：限制像素比，降低阴影分辨率，帧率 30 fps
  calm: boolean                                                  // 系统启用“减少动态效果”
  closed: boolean                                                // 四面覆膜，用于内部视角
  tags: HTMLElement[]                                            // 四个分区的标牌，跟随场景移动
  pick(zone: number): void
  touched(): void                                                // 用户手动旋转镜头
  sky(s: Sky): void
  lost(): void                                                   // WebGL 上下文丢失
}

export class HouseScene {
  private renderer: THREE.WebGLRenderer
  private scene = new THREE.Scene()
  private eye: Eye
  private sun = new THREE.DirectionalLight('#fff', 3)
  private hemi = new THREE.HemisphereLight('#dcecff', '#a8a291', 0.8)
  private soil: THREE.MeshStandardMaterial                       // 地面
  private looks: ZoneLook[]
  private gears: Gear[]
  private targets = Array.from({ length: ZONES }, (_, i) => makeTarget(i))
  private marker = makeMarker()
  private rover: Rover
  private clock: Follow | null = null
  private G = new Follow(0, 0.8)
  private to = { minute: 0, G: 0 }
  private night = 0
  private last = 0
  private off: () => void

  constructor(private host: HTMLElement, pad: Pad, private o: SceneOptions) {
    const r = this.renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, powerPreference: o.phone ? 'low-power' : 'high-performance' })
    r.setPixelRatio(Math.min(devicePixelRatio, o.phone ? 1.5 : 2))
    r.setClearColor(0, 0)
    r.toneMapping = THREE.ACESFilmicToneMapping
    r.shadowMap.enabled = true
    r.shadowMap.type = o.phone ? THREE.PCFShadowMap : THREE.PCFSoftShadowMap
    r.shadowMap.autoUpdate = !o.phone
    host.prepend(r.domElement)

    const m = makeMaterials(), tex = makeTextures(), env = new THREE.PMREMGenerator(r), stripes = makeStripes(), concrete = makeConcrete()
    this.scene.environment = env.fromScene(new RoomEnvironment(), 0.04).texture
    env.dispose()
    this.sun.castShadow = true
    this.sun.shadow.mapSize.setScalar(o.phone ? 1024 : 4096)
    Object.assign(this.sun.shadow.camera, { left: -23, right: 23, top: 15, bottom: -15, near: 1, far: 90 })
    Object.assign(this.sun.shadow, { bias: -0.0004, normalBias: 0.035, radius: 3 })
    this.sun.target.position.set(L / 2, 0, 0)
    this.scene.add(this.sun, this.sun.target, this.hemi, this.marker)
    this.soil = buildHouse(this.scene, m, o.closed)
    plantAll(this.scene, o.phone)
    this.looks = this.targets.map((_, i) => new ZoneLook(this.scene, i, stripes, tex.halo, concrete))
    this.gears = this.targets.map((_, i) => new Gear(this.scene, i, m, tex, o.phone))
    this.rover = new Rover(this.scene, m, tex.halo)

    this.eye = new Eye(r.domElement, pad, o, () => this.rover.body.position.x)
    this.off = this.listen(r.domElement)
    this.resize()
  }

  private listen(el: HTMLCanvasElement) {
    let down = { x: 0, y: 0 }
    const press = (e: PointerEvent) => { down = { x: e.clientX, y: e.clientY } }
    const dragged = (e: PointerEvent) => Math.hypot(e.clientX - down.x, e.clientY - down.y) > 6
    const hold = () => { this.eye.hold(); this.o.touched() }
    const move = (e: PointerEvent) => { if (e.buttons && dragged(e)) hold() }
    const lift = (e: PointerEvent) => {
      if (dragged(e)) return
      const b = el.getBoundingClientRect(), ray = new THREE.Raycaster()
      ray.setFromCamera(new THREE.Vector2((e.clientX - b.left) / b.width * 2 - 1, 1 - (e.clientY - b.top) / b.height * 2), this.eye.camera)
      const hit = ray.intersectObjects(this.targets)[0]
      if (hit) this.o.pick(this.targets.indexOf(hit.object as typeof this.targets[0]) + 1)
    }
    const lost = (e: Event) => { e.preventDefault(); this.o.lost() }
    const size = new ResizeObserver(() => this.resize())
    size.observe(this.host)
    el.addEventListener('pointerdown', press)
    el.addEventListener('pointermove', move)
    el.addEventListener('wheel', hold, { passive: true })
    el.addEventListener('pointerup', lift)
    el.addEventListener('webglcontextlost', lost)
    return () => {
      size.disconnect()
      el.removeEventListener('pointerdown', press)
      el.removeEventListener('pointermove', move)
      el.removeEventListener('wheel', hold)
      el.removeEventListener('pointerup', lift)
      el.removeEventListener('webglcontextlost', lost)
    }
  }

  private resize() {
    const { clientWidth: w, clientHeight: h } = this.host
    if (!w || !h) return
    this.renderer.setSize(w, h)
    this.eye.resize(w, h)
  }
  setPad(pad: Pad) { this.eye.setPad(pad) }
  look(view: View, zone: number) { this.eye.look(view, zone) }

  /** 每分钟更新一次。doors、wet：开门或洒水的分区；ring：分区边框闪烁，bad 为红色，mild 为金色；limit：湿度报警阈值 */
  update(s: State, doors: number[], wet: number[], ring: (string | null)[], limit: number) {
    s.zones.forEach((z, i) => {
      this.looks[i].set(wetColor(z.RHfix, limit), z.lost ? null : ring[i] ?? null, !!z.lost)
      this.gears[i].set(z.u, doors.includes(i + 1), wet.includes(i + 1))
    })
    this.to = { minute: s.t % 1440, G: s.out.G }
    this.clock ??= new Follow(this.to.minute, 0.8)
    if (this.o.phone) this.renderer.shadowMap.needsUpdate = true
  }
  car(c: CarState) { this.rover.aim(c.x, c.state, performance.now()) }
  select(zone: number) { this.marker.position.x = zoneX(zone - 1) }
  run(on: boolean) { this.renderer.setAnimationLoop(on ? this.frame : null) }

  private frame = (now: number) => {
    if (this.o.phone && now - this.last < 30) return
    const dt = Math.min(0.1, (now - this.last) / 1000), { o, eye: { camera } } = this
    this.last = now
    this.daylight(dt)
    const zoom = this.renderer.domElement.height / (2 * Math.tan(camera.fov * Math.PI / 360))
    this.looks.forEach(l => l.tick(now, dt, this.night, o.calm))
    this.gears.forEach(g => g.tick(dt, zoom, o.calm))
    const moved = this.rover.tick(now, dt, this.night, o.calm)
    if (o.phone && Math.abs(moved) > 1e-3) this.renderer.shadowMap.needsUpdate = true
    this.eye.tick(now, dt, moved)
    this.renderer.render(this.scene, camera)
    this.placeTags()
  }

  /** 时间跳变较大时，太阳位置快速过渡 */
  private daylight(dt: number) {
    if (!this.clock) return
    const { calm } = this.o, to = this.to.minute + 1440 * Math.round((this.clock.x - this.to.minute) / 1440)              // 跨越午夜时连续变化，不经过白天
    const minute = calm ? this.clock.jump(to) : this.clock.step(to, dt)
    const s = skyAt(minute, calm ? this.G.jump(this.to.G) : this.G.step(this.to.G, dt)), { sun, hemi } = this
    this.night = s.night
    if (s.night > 0.6) {                                         // 月光
      sun.color.set('#aab8ff')
      sun.intensity = 0.36
      sun.position.set(L / 2 - 14, 24, 16)
    } else {
      sun.color.set('#ffb277').lerp(new THREE.Color('#fff3df'), Math.min(1, s.up * 1.6))
      sun.intensity = 0.7 + 3.6 * s.light
      sun.position.set(L / 2 - Math.cos(s.angle) * 24, 7 + 19 * s.up, 15)
    }
    hemi.color.set(s.top).lerp(new THREE.Color('#ffffff'), 0.45)
    hemi.intensity = 1.05 - 0.8 * s.night
    this.scene.environmentIntensity = 0.42 - 0.32 * s.night
    this.renderer.toneMappingExposure = 1 + 0.2 * s.night
    this.soil.color.set('#ffffff').lerp(new THREE.Color('#524d85'), Math.min(1, s.night * 1.5))       // 降低地面亮度，突出棚内灯光
    this.o.sky(s)
  }

  private p = new THREE.Vector3()
  private placeTags() {
    const { clientWidth: w, clientHeight: h } = this.host
    this.o.tags.forEach((el, i) => {
      this.p.set(zoneX(i), TOP + 0.55, 0).project(this.eye.camera)
      const x = (this.p.x + 1) / 2 * w, y = (1 - this.p.y) / 2 * h
      const on = this.p.z < 1 && x > this.eye.pad.left + 48 && x < w - 48 && y > 0 && y < h      // 不显示部分超出画面的标牌
      el.style.visibility = on ? 'visible' : 'hidden'
      if (on) el.style.transform = `translate(${x.toFixed(1)}px, ${y.toFixed(1)}px)`
    })
  }

  dispose() {
    this.run(false)
    this.off()
    this.eye.controls.dispose()
    disposeTree(this.scene)
    this.scene.environment?.dispose()
    this.sun.dispose()
    this.renderer.dispose()
    this.renderer.forceContextLoss()
    this.renderer.domElement.remove()
  }
}
