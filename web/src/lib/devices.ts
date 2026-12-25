import { DEVICES, type Alarm, type Device, type ZoneState } from '../types'
import type { IconName } from '../components/AppIcon.vue'
import { ALARMS } from './alarms'
import { fmt } from './format'

export const NAME: Record<Device, string> = {
  heat: '加热', fan: '风机', window: '侧窗', co2: 'CO₂ 补给', shade: '遮阳', mist: '喷雾', lamp: '补光', drip: '滴灌',
}
/** 仅有开、关两种状态的设备，其余可连续调节 */
export const ON_OFF: ReadonlySet<Device> = new Set<Device>(['shade', 'mist', 'lamp', 'drip'])

export const isOn = (u: number) => u >= 0.005                    // 低于该值时显示为 0 %
export const isManual = (mask: number, i: number) => (mask >> i & 1) === 1
/** 是否由安全保护接管。棚温过高时接管加热、风机、侧窗和补光，过低时接管加热、风机和侧窗，与控制器一致；其余设备仍可手动控制 */
export const isGuarded = (z: ZoneState, d: Device) => !!z.guard && (d === 'heat' || d === 'fan' || d === 'window' || (d === 'lamp' && z.T > 20))
export const guardText = (z: ZoneState) => `安全保护生效中，${DEVICES.filter(d => isGuarded(z, d)).map(d => NAME[d]).join('、')}暂不可手动控制`

/** 开度的文字说明：开关型显示“开启”，其余显示百分数 */
export const openText = (d: Device, u: number) => (ON_OFF.has(d) ? (u >= 0.5 ? '开启' : '关闭') : fmt.open(u))

/** 正在运行的设备 */
export const running = (z: ZoneState) => DEVICES.flatMap((d, i) => (isOn(z.u[i]) ? [{ d, text: ON_OFF.has(d) ? NAME[d] : `${NAME[d]} ${fmt.open(z.u[i])}` }] : []))

/** 分区的异常状态。tone：bad 严重，mild 一般，lost 通信中断，note 提示（不影响数值显示） */
export interface Trouble { icon: IconName; text: string; tone: 'bad' | 'mild' | 'lost' | 'note' }
const ORDER = { lost: 0, bad: 0, mild: 1, note: 2 }

/** 分区当前的异常，按严重程度排序。alarms 为未恢复的报警 */
export function troubles(z: ZoneState, zone: number, alarms: Alarm[]): Trouble[] {
  if (z.lost) return [{ icon: 'lost', text: '通信中断', tone: 'lost' }]                          // 通信中断时数据已过期，不再判断其他异常
  const list: Trouble[] = z.guard ? [{ icon: 'guard', text: '保护中', tone: 'bad' }] : []
  for (const a of alarms) {
    if (a.zone === zone && a.end === null && a.kind !== 'lost' && a.kind !== 'guard') list.push({ icon: ALARMS[a.kind].icon, text: a.kind === 'bias' ? `已校正 ${fmt.RH(Math.abs(z.RH - z.RHfix))}` : ALARMS[a.kind].name, tone: a.level ? 'bad' : 'note' })
  }
  if (z.doubt) list.push({ icon: 'doubt', text: '待校准', tone: 'mild' })
  return list.sort((a, b) => ORDER[a.tone] - ORDER[b.tone])
}
/** 需要代替湿度显示的异常 */
export const alertOf = (list?: Trouble[]) => list?.find(b => b.tone !== 'note')
