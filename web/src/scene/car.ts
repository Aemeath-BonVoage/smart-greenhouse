/** 巡检小车：四轮底盘、顶部激光雷达、后部测量杆 */
import * as THREE from 'three'
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js'
import type { CarMode } from '../types'
import { shield } from './house'
import { Batch, flat, HOME, std, toScene, type Materials } from './kit'
import { Follow, Glide } from './motion'

const SIZE = 1.35, WHEEL = 0.15 * SIZE
const LAMP: Record<CarMode, string> = {                          // 测量杆的状态灯
  dock: '#4bb27a', drive: '#4bb27a', back: '#4bb27a', idle: '#4bb27a', wait: '#e0a02c', align: '#e0a02c', measure: '#e0a02c',
}

export class Rover {
  readonly body = new THREE.Group()
  private wheels: THREE.Group[] = []
  private beam = std('#fffbe8', { emissive: '#fff2c4', emissiveIntensity: 2 })
  private lamp = std('#4bb27a', { emissive: '#4bb27a', emissiveIntensity: 1.8 })
  private pool: THREE.MeshBasicMaterial                          // 夜间车灯照亮的区域
  private rings: THREE.Mesh<THREE.BufferGeometry, THREE.MeshBasicMaterial>[] = []      // 测量时的扩散环
  private glide = new Glide(HOME)
  private ease = new Follow(HOME, 0.32)
  private mode: CarMode = 'dock'
  private fresh = true

  constructor(scene: THREE.Object3D, m: Materials, halo: THREE.Texture) {
    const b = new Batch(), box = (w: number, h: number, d: number, r: number) => new RoundedBoxGeometry(w, h, d, 5, r)
    b.add(box(0.96, 0.17, 0.56, 0.05), m.dark, 0, 0.23, 0)
      .add(box(0.84, 0.22, 0.52, 0.085), m.white, -0.01, 0.4, 0)
      .add(box(0.66, 0.036, 0.528, 0.012), m.purple, -0.01, 0.35, 0)
      .add(box(0.5, 0.03, 0.36, 0.012), m.dark, -0.06, 0.515, 0)
    for (const x of [-0.49, 0.49]) b.add(box(0.07, 0.11, 0.52, 0.03), m.rubber, x, 0.23, 0)
    for (const [r, h, y] of [[0.078, 0.05, 0.545], [0.068, 0.035, 0.588], [0.075, 0.022, 0.616]]) b.add(new THREE.CylinderGeometry(r, r, h, 28), m.dark, 0.2, y, 0)
    b.add(new THREE.CylinderGeometry(0.05, 0.06, 0.04, 20), m.dark, -0.2, 0.545, 0)
      .add(new THREE.CylinderGeometry(0.018, 0.018, 0.78, 12), m.steel, -0.2, 0.94, 0)
      .add(box(0.13, 0.15, 0.1, 0.02), m.white, -0.2, 1.12, 0)
    shield(b, m.white, -0.2, 1.31, 0, 0.95)
    b.into(this.body)
    const bright = new Batch().add(new THREE.TorusGeometry(0.032, 0.01, 8, 28).rotateX(Math.PI / 2), this.lamp, -0.2, 1.205, 0)
    for (const z of [-0.16, 0.16]) bright.add(box(0.02, 0.045, 0.11, 0.009), this.beam, 0.41, 0.41, z)
    bright.into(this.body, false)

    for (const x of [-0.29, 0.29]) for (const z of [-0.315, 0.315]) {
      const w = new Batch(), g = new THREE.Group(), disc = (r: number, h: number, s: number) => new THREE.CylinderGeometry(r, r, h, s).rotateX(Math.PI / 2)
      w.add(new THREE.TorusGeometry(0.105, 0.045, 12, 32), m.rubber).add(disc(0.078, 0.07, 28), m.steel).add(disc(0.026, 0.084, 16), m.purple)
      for (let k = 0; k < 5; k++) w.add(disc(0.01, 0.078, 8), m.dark, 0.052 * Math.cos(k * 1.2566), 0.052 * Math.sin(k * 1.2566))
      w.into(g)
      g.position.set(x, 0.15, z)
      this.body.add(g)
      this.wheels.push(g)
    }

    this.pool = new THREE.MeshBasicMaterial({ map: halo, color: '#ffe9b8', transparent: true, opacity: 0, depthWrite: false, blending: THREE.AdditiveBlending })
    const pool = new THREE.Mesh(flat(2.6, 1.5), this.pool)
    pool.position.set(1.5, 0.03, 0)
    this.body.add(pool)
    for (let i = 0; i < 3; i++) {
      const ring = new THREE.Mesh(new THREE.RingGeometry(0.94, 1, 56).rotateX(-Math.PI / 2),
        new THREE.MeshBasicMaterial({ color: '#e0a02c', transparent: true, depthWrite: false, side: THREE.DoubleSide, toneMapped: false }))
      ring.position.set(-0.2, 1.36, 0)
      this.body.add(ring)
      this.rings.push(ring)
    }
    this.body.scale.setScalar(SIZE)
    this.body.position.x = HOME
    scene.add(this.body)
  }

  aim(x: number, mode: CarMode, now: number) {
    const to = toScene(x)
    if (this.fresh) {                                            // 首次收到位置时直接到位，不从充电桩滑行过来
      this.glide = new Glide(to)
      this.ease.jump(to)
      this.fresh = false
    }
    this.glide.aim(to, now)
    this.mode = mode
    this.lamp.color.set(LAMP[mode])
    this.lamp.emissive.set(LAMP[mode])
  }

  /** 返回该帧的位移 */
  tick(now: number, dt: number, night: number, calm: boolean) {
    const was = this.body.position.x, goal = this.glide.at(now)
    const x = calm ? this.ease.jump(goal) : this.ease.step(goal, dt)
    this.body.position.x = x
    if (!calm) for (const w of this.wheels) w.rotation.z -= (x - was) / WHEEL
    this.pool.opacity = 0.55 * night
    this.rings.forEach((r, i) => {
      const k = calm ? (i + 1) / 3 : (now / 1800 + i / 3) % 1
      r.visible = this.mode === 'measure'
      r.scale.setScalar(0.15 + 1.35 * k)
      r.material.opacity = 0.75 * (1 - k)
    })
    return x - was
  }
}
