/** 生菜。每个分区使用一个 InstancedMesh */
import * as THREE from 'three'
import { mergeGeometries } from 'three/addons/utils/BufferGeometryUtils.js'
import { BED, flat, many, std, ZONES, zoneX } from './kit'

const GAP = 0.45                                                 // 株距 m

/** 单株生菜：外圈叶片展开、内圈直立，叶缘带褶皱。coarse：手机端使用的低面数模型 */
function lettuce(coarse: boolean) {
  const parts: THREE.BufferGeometry[] = [], lo = new THREE.Color('#1f6a2b'), hi = new THREE.Color('#a6d25c'), c = new THREE.Color()
  const rings = coarse ? [[6, 1.2, 0.33], [5, 0.62, 0.28]] : [[7, 1.22, 0.33], [6, 0.86, 0.3], [5, 0.45, 0.24], [3, 0.16, 0.18]]
  rings.forEach(([n, tilt, len], r) => {
    for (let k = 0; k < n; k++) {
      const g = coarse ? new THREE.PlaneGeometry(1, 1, 2, 3) : new THREE.PlaneGeometry(1, 1, 6, 5)
      const p = g.attributes.position, col: number[] = []
      for (let i = 0; i < p.count; i++) {
        const v = p.getX(i) * 2, u = p.getY(i) + 0.5              // v 沿叶宽方向，u 由叶基到叶尖
        const w = len * 0.66 * Math.min(1, u * 2.6 + 0.12) * Math.sqrt(1 - 0.72 * Math.max(0, u - 0.45) ** 2 / 0.3)
        const reach = len * u * (1 - 0.2 * v * v * u), bend = tilt * (0.3 + 0.7 * u)
        const ruffle = 0.05 * len * 3 * u * v * v * Math.sin(v * 9 + u * 7 + k * 2.1 + r)
        p.setXYZ(i, v * w, reach * Math.cos(bend) + 0.015 + ruffle + 0.12 * len * v * v * u, reach * Math.sin(bend) + 0.01)
        c.copy(lo).lerp(hi, Math.min(1, 0.05 + 0.55 * u * u + 0.3 * u * v * v + 0.1 * r))
        col.push(c.r, c.g, c.b)
      }
      g.setAttribute('color', new THREE.Float32BufferAttribute(col, 3))
      g.rotateY(k / n * Math.PI * 2 + r * 0.6)
      parts.push(g)
    }
  })
  const g = mergeGeometries(parts)
  parts.forEach(p => p.dispose())
  g.computeVertexNormals()
  return g
}

export function plantAll(scene: THREE.Object3D, coarse: boolean) {
  let seed = 20261224
  const rnd = () => (seed = seed * 16807 % 2147483647) / 2147483647
  const geo = lettuce(coarse), tint = new THREE.Color()
  const mat = new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.72, side: THREE.DoubleSide })
  const soil = std('#4a382a', { roughness: 1 })
  const along = Math.floor((BED.len - 0.25) / GAP), across = 5
  for (let i = 0; i < ZONES; i++) {
    const at: number[][] = []
    for (const side of [-1, 1]) {
      const top = new THREE.Mesh(flat(BED.len - 0.16, BED.w - 0.16), soil)
      top.position.set(zoneX(i), BED.h + 0.004, side * BED.z)
      top.receiveShadow = true
      scene.add(top)
      for (let a = 0; a < along; a++) for (let j = 0; j < across; j++) at.push([
        zoneX(i) + (a - (along - 1) / 2) * GAP + (rnd() - 0.5) * 0.06, BED.h,
        side * BED.z + (j - (across - 1) / 2) * 0.46 + (rnd() - 0.5) * 0.06, rnd() * 6.28, 0.76 + rnd() * 0.3,
      ])
    }
    const plants = many(geo, mat, at, !coarse)
    // 每张种植床中间一行为红叶品种，深浅随机
    at.forEach((_, k) => plants.setColorAt(k, k % across === 2 ? tint.setRGB(1.5, 0.3, 1.25).multiplyScalar(0.62 + rnd() * 0.25)
      : tint.setHSL(0.22 + rnd() * 0.08, 0.3, 0.74 + rnd() * 0.22)))
    scene.add(plants)
  }
}
