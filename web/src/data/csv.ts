/** 演示模式导出的表格：每分钟每分区一行，列与后端一致 */
import { NAME } from '../lib/devices'
import { toInput } from '../lib/format'
import { type Column, DEVICES, type History } from '../types'

/** UTF-8 BOM，供 Excel 识别编码 */
export const BOM = '\ufeff'

/** light：当日累计光照，历史数据中不含该列 */
export function toCsv(zones: { name: string; h: History; light: number[] }[]): string {
  const head = ['时间', '区号', '区名', '温度 ℃', '湿度 %RH', '湿度读数 %RH', 'CO₂ ppm', 'CO₂ 读数 ppm', '土壤水分 %', '当日累计光照 mol/m²',
    ...DEVICES.map(d => `${NAME[d]} 0～1`), '室外温度 ℃', '室外湿度 %RH', '日照 W/m²', '设定温度 ℃', '设定湿度 %RH']
  const cell = (v: number | null | undefined) => (v == null ? '' : String(Number(v.toFixed(3))))
  const rows = zones.map(({ name, h, light }, z) => {
    const columns: Column[] = [h.T, h.RHfix, h.RH, h.CO2fix, h.CO2, h.soil, light, ...h.u, h.out.T, h.out.RH, h.out.G, h.set.T, h.set.RH]
    const title = `"${/^[=+\-@]/.test(name) ? "'" : ''}${name.replaceAll('"', '""')}"`                 // 以 = 开头的内容会被 Excel 识别为公式
    return h.t.map((t, i) => [toInput(t).replace('T', ' '), z + 1, title, ...columns.map(c => cell(c[i]))].join(','))
  })
  return BOM + [head.join(','), ...(rows[0] ?? []).flatMap((_, i) => rows.map(r => r[i]))].join('\r\n')
}
