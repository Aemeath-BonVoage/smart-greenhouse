/** 分区内的执行机构与侧门。开度变化时平滑过渡，模拟电机与阀门的动作过程 */
import * as THREE from 'three'
import { mergeGeometries } from 'three/addons/utils/BufferGeometryUtils.js'
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js'
import { HALF } from '../lib/arch'
import { DEVICES, type Device } from '../types'
import { Drops } from './drops'
import { Batch, BED, flat, LEN, paint, pipe, std, type Materials, zoneX } from './kit'
import { Follow } from './motion'

type Part = Device | 'door' | 'splash'
const SLOW: Record<Part, number> = { heat: 2.6, fan: 1.8, window: 2.6, co2: 1, shade: 2.8, mist: 1, lamp: 0.5, drip: 0.8, door: 0.9, splash: 0.6 }
const FACE = [-1, 1].flatMap(s => [s * (BED.z - BED.w / 2), s * (BED.z + BED.w / 2)])        // 种植床的四条长边

/** 四个分区共用的贴图 */
export const makeTextures = () => ({
  halo: paint(128, 128, g => {
    const r = g.createRadialGradient(64, 64, 0, 64, 64, 64)
    r.addColorStop(0, 'rgba(255,255,255,.85)'); r.addColorStop(0.25, 'rgba(255,255,255,.28)'); r.addColorStop(1, 'rgba(255,255,255,0)')
    g.fillStyle = r
    g.fillRect(0, 0, 128, 128)
  }),
  strip: paint(4, 64, g => {
    const r = g.createLinearGradient(0, 0, 0, 64)
    r.addColorStop(0, 'rgba(255,255,255,0)'); r.addColorStop(0.5, 'rgba(255,255,255,1)'); r.addColorStop(1, 'rgba(255,255,255,0)')
    g.fillStyle = r
    g.fillRect(0, 0, 4, 64)
  }),
  net: paint(16, 16, g => { g.fillStyle = '#4a4752'; g.fillRect(0, 0, 16, 16); g.fillStyle = '#b9b7c0'; g.fillRect(0, 0, 7, 16) }),
})
export type Textures = ReturnType<typeof makeTextures>

export class Gear {
  private aim: Record<Part, number>
  private at: Record<Part, Follow>
  private rotor = new THREE.Group()
  private film: THREE.Mesh
  private roll: THREE.Mesh
  private net: THREE.Mesh
  private leaf = new THREE.Group()
  private hot = std('#b7aaa4', { metalness: 0.5, roughness: 0.4, emissive: '#ff4a12', emissiveIntensity: 0 })
  private warm: THREE.MeshBasicMaterial
  private hose = std('#33353c', { roughness: 0.5, emissive: '#2f9be8', emissiveIntensity: 0 })
  private tube = std('#eee6ee', { emissive: '#ffd0ec', emissiveIntensity: 0 })
  private halo: THREE.PointsMaterial
  private light: THREE.PointLight | null = null
  private puddle: THREE.Mesh<THREE.BufferGeometry, THREE.MeshStandardMaterial>
  private drops: Partial<Record<Part, Drops[]>>

  constructor(scene: THREE.Object3D, i: number, m: Materials, tex: Textures, phone: boolean) {
    const g = new THREE.Group(), fixed = new Batch(), parts = [...DEVICES, 'door', 'splash'] as Part[]
    g.position.x = zoneX(i)
    scene.add(g)
    this.aim = Object.fromEntries(parts.map(p => [p, 0])) as Record<Part, number>
    this.at = Object.fromEntries(parts.map(p => [p, new Follow(0, SLOW[p])])) as Record<Part, Follow>
    const put = (geo: THREE.BufferGeometry, mat: THREE.Material, x = 0, y = 0, z = 0, cast = true, into: THREE.Object3D = g) => {
      const o = new THREE.Mesh(geo, mat)
      o.position.set(x, y, z)
      o.castShadow = o.receiveShadow = cast
      into.add(o)
      return o
    }

    // 风机：位于内墙中央
    const fy = 0.98, side = 1.4
    for (const s of [-1, 1]) {
      fixed.add(new THREE.BoxGeometry(side, 0.1, 0.3), m.white, 0, fy + s * (side / 2 - 0.05), -HALF)
      fixed.add(new THREE.BoxGeometry(0.1, side, 0.3), m.white, s * (side / 2 - 0.05), fy, -HALF)
    }
    fixed.add(new THREE.TorusGeometry(0.61, 0.05, 10, 48), m.steel, 0, fy, -HALF + 0.05)
    for (const r of [0.22, 0.42]) fixed.add(new THREE.TorusGeometry(r, 0.009, 6, 40), m.steel, 0, fy, -HALF + 0.17)
    this.rotor.position.set(0, fy, -HALF + 0.04)
    g.add(this.rotor)
    const blade = (k: number) => new THREE.BoxGeometry(0.24, 0.46, 0.02).rotateY(0.55).translate(0, 0.33, 0).rotateZ(k * Math.PI * 0.4)
    put(mergeGeometries([0, 1, 2, 3, 4].map(blade)), m.steel, 0, 0, 0, false, this.rotor)
    put(new THREE.CylinderGeometry(0.11, 0.11, 0.14, 20).rotateX(Math.PI / 2), m.purple, 0, 0, 0.03, false, this.rotor)

    // 侧窗：风机两侧各一扇，薄膜自下而上卷起
    const w = 2.9, h = 1.36, top = 1.67, cx = [-1, 1].map(s => s * (side / 2 + 0.12 + w / 2))
    for (const x of cx) for (const [dw, dh, dx, dy] of [[w + 0.1, 0.05, 0, 0], [w + 0.1, 0.05, 0, -h], [0.05, h, -w / 2, -h / 2], [0.05, h, w / 2, -h / 2]])
      fixed.add(new THREE.BoxGeometry(dw, dh, 0.07), m.white, x + dx, top + dy, -HALF)
    const cover = std('#f6fafb', { transparent: true, opacity: 0.82, side: THREE.DoubleSide, roughness: 0.35 })
    this.film = put(mergeGeometries(cx.map(x => new THREE.PlaneGeometry(w, h).translate(x, -h / 2, 0))), cover, 0, top, -HALF + 0.02, false)
    this.roll = put(mergeGeometries(cx.map(x => pipe(0.045, w, 12).translate(x, 0, 0))), m.steel, 0, top - h, -HALF + 0.05)

    // 遮阳网：沿通道方向展开
    fixed.add(new THREE.CylinderGeometry(0.06, 0.06, 6.5, 12).rotateX(Math.PI / 2), m.steel, -LEN / 2 + 0.12, 2.76, 0)
    const net = tex.net.clone()
    net.repeat.set(1, 60)
    this.net = put(flat(LEN - 0.3, 6.5).translate((LEN - 0.3) / 2, 0, 0), new THREE.MeshStandardMaterial({
      map: net, transparent: true, opacity: 0.6, side: THREE.DoubleSide, depthWrite: false, roughness: 0.6,
    }), -LEN / 2 + 0.15, 2.76, 0, false)

    // 补光灯
    const lamps = [-2.45, 0, 2.45].flatMap(x => [-BED.z, BED.z].map(z => [x, 2.46, z]))
    for (const [x, y, z] of lamps) {
      fixed.add(new RoundedBoxGeometry(1.9, 0.09, 0.26, 2, 0.03), m.white, x, y, z)
      for (const dx of [-0.6, 0.6]) fixed.add(new THREE.CylinderGeometry(0.007, 0.007, 0.8, 5), m.dark, x + dx, y + 0.42, z)
    }
    put(mergeGeometries(lamps.map(([x, y, z]) => new THREE.BoxGeometry(1.78, 0.02, 0.18).translate(x, y - 0.05, z))), this.tube, 0, 0, 0, false)
    this.halo = new THREE.PointsMaterial({
      map: tex.halo, color: '#ffc2e6', size: 3.4, transparent: true, opacity: 0, depthWrite: false, blending: THREE.AdditiveBlending,
    })
    g.add(new THREE.Points(new THREE.BufferGeometry().setFromPoints(lamps.map(([x, y, z]) => new THREE.Vector3(x, y - 0.1, z))), this.halo))
    if (!phone) {
      this.light = new THREE.PointLight('#ffb4e0', 0, 11, 1.5)
      this.light.position.set(0, 2.2, 0.4)
      g.add(this.light)
    }

    // 加热管沿种植床长边布置，加热时地面呈暖色；滴灌管位于床沿
    put(mergeGeometries(FACE.flatMap(z => [0.16, 0.3].map(y => pipe(0.036, BED.len - 0.1, 10).translate(0, y, z + (Math.abs(z) > BED.z ? 0.07 : -0.07) * Math.sign(z))))), this.hot)
    this.warm = new THREE.MeshBasicMaterial({ map: tex.strip, color: '#ff5a1c', transparent: true, opacity: 0, depthWrite: false, blending: THREE.AdditiveBlending })
    put(mergeGeometries(FACE.map(z => flat(BED.len, 1.1).translate(0, 0.02, z))), this.warm, 0, 0, 0, false)
    this.hose.emissiveMap = paint(4, 32, c => { c.fillStyle = '#555'; c.fillRect(0, 0, 4, 32); c.fillStyle = '#fff'; c.fillRect(0, 0, 4, 13) })
    this.hose.emissiveMap.repeat.set(1, 18)
    put(mergeGeometries(FACE.map(z => pipe(0.032, BED.len - 0.3, 8).translate(0, BED.h + 0.04, z + (Math.abs(z) > BED.z ? -0.1 : 0.1) * Math.sign(z)))), this.hose)

    // 侧门，朝向镜头一侧
    const dx = -LEN / 2 + 0.55, dw = 1.05, dh = 2.05
    for (const x of [0, dw]) fixed.add(new THREE.BoxGeometry(0.08, dh + 0.06, 0.1), m.white, dx + x, dh / 2, HALF + 0.03)
    fixed.add(new THREE.BoxGeometry(dw + 0.08, 0.08, 0.1), m.white, dx + dw / 2, dh + 0.03, HALF + 0.03)
    this.leaf.position.set(dx + 0.04, 0, HALF + 0.03)
    g.add(this.leaf)
    const rail = new Batch()
    for (const y of [0.06, dh - 0.06]) rail.add(new THREE.BoxGeometry(dw - 0.08, 0.07, 0.05), m.steel, dw / 2 - 0.04, y, 0)
    for (const x of [0.04, dw - 0.12]) rail.add(new THREE.BoxGeometry(0.06, dh - 0.08, 0.05), m.steel, x, dh / 2, 0)
    rail.add(new THREE.SphereGeometry(0.05, 12, 8), m.gold, dw - 0.13, 1.0, 0.05)
    rail.into(this.leaf)
    put(new THREE.PlaneGeometry(dw - 0.16, dh - 0.16), std('#eef6f8', { transparent: true, opacity: 0.55, side: THREE.DoubleSide }), dw / 2 - 0.04, dh / 2, 0, false, this.leaf)
    fixed.into(g)

    this.puddle = new THREE.Mesh(new THREE.CircleGeometry(1.7, 40).rotateX(-Math.PI / 2).scale(1.3, 1, 0.62),
      std('#7fb6cc', { transparent: true, opacity: 0, roughness: 0.06, metalness: 0.2 }))
    this.puddle.position.y = 0.016
    g.add(this.puddle)

    const n = phone ? 0.45 : 1
    const drops = (y: number, z: number, x: number, count: number, o: Omit<ConstructorParameters<typeof Drops>[0], 'count'>) => {
      const d = new Drops({ ...o, count: Math.round(count * n) })
      d.position.set(x, y, z)
      g.add(d)
      return d
    }
    this.drops = {
      mist: [
        drops(2.4, 0, 0, 900, { color: '#ffffff', size: 0.055, box: [7.2, 0.1, 6], speed: [0.06, -0.42, 0], spread: 0.45, fall: 0.08, life: 3.6, alpha: 0.85 }),
        drops(2.0, 0, 0, 34, { color: '#f4fafc', size: 2.2, box: [6.6, 0.6, 5.4], speed: [0.1, -0.2, 0], spread: 0.3, fall: 0, life: 6, alpha: 0.11 }),
      ],
      co2: [drops(0.15, 0, 0, 150, { color: '#fff0c4', size: 0.15, box: [7, 0.1, 1.7], speed: [0, 0.5, 0], spread: 0.25, fall: -0.05, life: 3.4, alpha: 0.5 })],
      drip: [drops(BED.h + 0.06, 0, 0, 160, { color: '#58b4f0', size: 0.06, box: [7, 0.02, 7.2], speed: [0, 0, 0], spread: 0.1, fall: 1.6, life: 0.7, alpha: 0.9 })],
      door: [drops(1.0, HALF, dx + dw / 2, 170, { color: '#e3f3ff', size: 0.13, box: [0.9, 1.7, 0.3], speed: [0.35, -0.12, -1.3], spread: 0.8, fall: 0.05, life: 3, alpha: 0.6 })],
      splash: [drops(0.05, 0, 0, 320, { color: '#cfeafa', size: 0.07, box: [1.2, 0.05, 0.6], speed: [0, 3.2, 0], spread: 2.8, fall: 9.8, life: 0.72, alpha: 0.9 })],
    }
  }

  /** u 为 8 种设备的开度。door、splash：开门、洒水扰动 */
  set(u: number[], door: boolean, splash: boolean) {
    DEVICES.forEach((d, i) => { this.aim[d] = u[i] })
    this.aim.door = +door
    this.aim.splash = +splash
  }

  tick(dt: number, zoom: number, calm: boolean) {
    const now = {} as Record<Part, number>
    for (const p of Object.keys(this.at) as Part[]) now[p] = calm ? this.at[p].jump(this.aim[p]) : this.at[p].step(this.aim[p], dt)
    if (!calm) this.rotor.rotation.z -= dt * (now.fan > 0.004 ? 1.5 + now.fan * 15 : 0)
    const shut = 1 - 0.9 * now.window
    this.film.scale.y = shut
    this.roll.position.y = 1.67 - 1.36 * shut
    this.roll.scale.set(1, 1 + now.window * 1.4, 1 + now.window * 1.4)
    this.net.visible = now.shade > 0.01
    this.net.scale.x = Math.max(0.01, now.shade)
    this.leaf.rotation.y = -1.9 * now.door
    this.hot.emissiveIntensity = 2.6 * now.heat
    this.warm.opacity = 0.5 * now.heat
    this.tube.emissiveIntensity = 3.2 * now.lamp
    this.halo.opacity = 0.5 * now.lamp
    if (this.light) this.light.intensity = 30 * now.lamp
    this.hose.emissiveIntensity = 1.5 * now.drip
    if (!calm) this.hose.emissiveMap!.offset.y -= dt * 0.9 * now.drip
    this.puddle.material.opacity = 0.75 * now.splash
    for (const [p, list] of Object.entries(this.drops)) for (const d of list) d.tick(now[p as Part], calm ? 0 : dt, zoom)
  }
}
