/** 场景公用部分：尺寸、材质、贴图与网格合并 */
import * as THREE from 'three'
import { mergeGeometries } from 'three/addons/utils/BufferGeometryUtils.js'

/** 实际通道长 48 m，场景中每个分区缩短为 8 m，便于在一屏内显示 */
export const LEN = 8, ZONES = 4, L = LEN * ZONES
export const HOME = 1.3                                          // 充电桩位于门内，避免小车停在门外
export const zoneX = (i: number) => (i + 0.5) * LEN
export const toScene = (x: number) => Math.max(HOME, x / 12 * LEN)
export const BED = { z: 2.42, w: 2.5, h: 0.34, len: LEN - 0.8 }

export const std = (color: string, o: THREE.MeshStandardMaterialParameters = {}) =>
  new THREE.MeshStandardMaterial({ color, roughness: 0.7, ...o })
export const makeMaterials = () => ({
  steel: std('#b4bcc3', { metalness: 0.65, roughness: 0.36 }), white: std('#f4f5f5', { roughness: 0.42 }),
  dark: std('#2a2c32', { roughness: 0.55 }), rubber: std('#17181b', { roughness: 0.95 }),
  purple: std('#63065f', { roughness: 0.45 }), gold: std('#c8923a', { metalness: 0.55, roughness: 0.38 }),
})
export type Materials = ReturnType<typeof makeMaterials>

/** 合并同材质网格，减少绘制调用 */
export class Batch {
  private parts = new Map<THREE.Material, THREE.BufferGeometry[]>()

  add(geo: THREE.BufferGeometry, mat: THREE.Material, x = 0, y = 0, z = 0) {
    const g = geo.index ? geo.toNonIndexed() : geo.clone()
    geo.dispose()
    this.parts.set(mat, [...(this.parts.get(mat) ?? []), g.translate(x, y, z)])
    return this
  }

  into(parent: THREE.Object3D, cast = true) {
    for (const [mat, list] of this.parts) {
      const m = new THREE.Mesh(mergeGeometries(list), mat)
      list.forEach(g => g.dispose())
      m.castShadow = cast
      m.receiveShadow = true
      parent.add(m)
    }
    return parent
  }
}

/** 实例化同一网格，参数为 [x, y, z, 转角, 缩放] */
export function many(geo: THREE.BufferGeometry, mat: THREE.Material, at: number[][], cast = true) {
  const m = new THREE.InstancedMesh(geo, mat, at.length), o = new THREE.Object3D()
  at.forEach(([x, y, z, turn = 0, size = 1], i) => {
    o.position.set(x, y, z)
    o.rotation.y = turn
    o.scale.setScalar(size)
    o.updateMatrix()
    m.setMatrixAt(i, o.matrix)
  })
  m.castShadow = cast
  m.receiveShadow = true
  return m
}

export const pipe = (r: number, len: number, sides = 8) => new THREE.CylinderGeometry(r, r, len, sides).rotateZ(Math.PI / 2)
export const flat = (w: number, d: number) => new THREE.PlaneGeometry(w, d).rotateX(-Math.PI / 2)

/** 平铺于地面的矩形框 */
export function frame(w: number, d: number, thick: number) {
  const corner = (a: number, b: number) => [[-a, -b], [a, -b], [a, b], [-a, b]].map(([x, y]) => new THREE.Vector2(x / 2, y / 2))
  const s = new THREE.Shape(corner(w, d))
  s.holes.push(new THREE.Path(corner(w - thick * 2, d - thick * 2).reverse()))
  return new THREE.ShapeGeometry(s).rotateX(-Math.PI / 2)
}

/** 以画布生成贴图 */
export function paint(w: number, h: number, draw: (g: CanvasRenderingContext2D) => void) {
  const c = document.createElement('canvas')
  c.width = w
  c.height = h
  draw(c.getContext('2d')!)
  const t = new THREE.CanvasTexture(c)
  t.colorSpace = THREE.SRGBColorSpace
  t.wrapS = t.wrapT = THREE.RepeatWrapping
  return t
}
/** 释放场景占用的显存 */
export function disposeTree(root: THREE.Object3D) {
  root.traverse(o => {
    const { geometry, material } = o as Partial<THREE.Mesh>
    geometry?.dispose()
    for (const m of [material ?? []].flat()) {
      for (const v of Object.values(m)) if (v instanceof THREE.Texture) v.dispose()
      m.dispose()
    }
  })
}
