/** 将接口数据转换为界面文字。name 将区号转换为名称 */
import type { IconName } from '../components/AppIcon.vue'
import type { BootReason, CarState, CommandRecord, Deed, HouseEvent, NoteKind, Role } from '../types'
import { NAME, ON_OFF } from './devices'
import { fmt, GAP, long, num } from './format'
import { spanText } from './plan'

type Named = (zone: number) => string

export const ROLES: Record<Role, { name: string; text: string }> = {
  owner: { name: '管理员', text: '全部功能，包括系统设置与成员管理' },
  operator: { name: '操作员', text: '设备控制、报警处理与农事记录' },
  viewer: { name: '访客', text: '仅可查看' },
}
export const NOTES: Record<NoteKind, { name: string; icon: IconName }> = {
  water: { name: '灌溉', icon: 'drip' }, feed: { name: '施肥', icon: 'feed' }, spray: { name: '施药', icon: 'mist' },
  plant: { name: '定植', icon: 'plant' }, harvest: { name: '采收', icon: 'harvest' }, other: { name: '其他', icon: 'note' },
}

/** 小车状态 */
export function carText(c: CarState, name: Named): string {
  const at = c.zone ? name(c.zone) : ''
  switch (c.state) {
    case 'dock': return '充电中'
    case 'drive': return at ? `正在前往 ${at}` : '行驶中'
    case 'wait': return '前方有障碍物，已停车等待'
    case 'align': return `已到达 ${at}，正在对准测点`
    case 'measure': return `正在测量 ${at}`
    case 'idle': return '测量完成，待命'
    case 'back': return '正在返回充电点'
  }
}

const more = (v: number, digits: number, unit: string) =>
  Number(Math.abs(v).toFixed(digits)) === 0 ? '无明显偏差' : `偏${v > 0 ? '高' : '低'} ${num(Math.abs(v), digits)}${GAP}${unit}`

export const BOOT: Record<BootReason, string> = {
  power: '上电启动', watchdog: '看门狗复位', update: '升级后首次启动', rollback: '新版本运行异常，已回滚', software: '软件复位',
}

export function eventText(e: HouseEvent, name: Named): { title: string; detail: string } {
  switch (e.type) {
    case 'doubt': return { title: `${name(e.zone)}湿度读数突变`, detail: `读数突${e.jump > 0 ? '增' : '降'} ${fmt.RH(Math.abs(e.jump))}，随后派小车现场校准` }
    case 'check': return { title: `${name(e.zone)}校准完成`, detail: `湿度读数${more(e.rh, 1, '%RH')}，CO₂ 读数${more(e.co2, 0, 'ppm')}` }
    case 'late': return { title: `${name(e.zone)}校准未完成`, detail: '小车 40 分钟内未返回测量结果，15 分钟后重新派车' }
    case 'lost': return { title: `${name(e.zone)}传感器通信中断`, detail: '连续 3 次读取失败' }
    case 'found': return { title: `${name(e.zone)}传感器通信恢复`, detail: '已恢复采集，随后派小车现场校准' }
    case 'boot': return { title: '控制器重启', detail: BOOT[e.reason] ?? String(e.reason) }
    case 'update': return e.ok ? { title: '控制器升级完成', detail: e.version ? `当前版本 ${e.version}` : '已更新至新版本' } : { title: '控制器升级失败', detail: e.why ?? '仍使用原版本' }
    default: return { title: '控制器消息', detail: '当前客户端版本不支持显示该消息' }                      // 控制器版本高于客户端
  }
}

export function commandText(c: CommandRecord['command'], name: Named): string {
  switch (c.type) {
    case 'plan': return c.plan.length < 2 ? `设定值修改为 ${fmt.T(c.plan[0]?.[1])}，${fmt.RH(c.plan[0]?.[2])}` : `设定计划修改为 ${c.plan.length} 个时段`
    case 'device': {
      const what = `${name(c.zone)}${c.device === 'co2' ? ' ' : ''}${NAME[c.device]}`
      if (c.value == null) return `${what}恢复自动控制`
      const how = ON_OFF.has(c.device) ? (c.value >= 0.5 ? '开启' : '关闭') : `设为 ${fmt.open(c.value)}`
      return `${what}手动${how}${c.minutes ? `，${long(c.minutes)}` : ''}`
    }
    case 'auto': return '全部设备恢复自动控制'
    case 'car': return `派小车校准 ${name(c.zone)}`
    case 'update': return `控制器升级${c.version ? `至 ${c.version}` : ''}`
    case 'settings': return c.alarms ? '修改报警设置' : c.notify ? '修改通知设置' : '修改大棚资料'
    case 'member': return memberText(c)
    case 'firmware': return `上传固件 ${c.version}`
    case 'house': return `删除 ${c.name}`
    default: return '其他操作'                                    // 后端版本高于客户端
  }
}
function memberText(c: Extract<Deed, { type: 'member' }>): string {
  switch (c.do) {
    case 'add': return `添加成员 ${c.name}（${ROLES[c.role].name}）`
    case 'role': return `将 ${c.name} 的角色改为${ROLES[c.role].name}`
    case 'password': return `重置 ${c.name} 的密码`
    case 'remove': return `删除成员 ${c.name}`
  }
}
/** 多时段计划逐段列出 */
export const planLines = (c: CommandRecord['command']) =>
  c.type === 'plan' && 'plan' in c && c.plan.length > 1 ? c.plan.map((s, i) => `${spanText(c.plan, i)}　${fmt.T(s[1])}，${fmt.RH(s[2])}`) : []

/** 指令执行结果 */
export function resultText(r: CommandRecord): string {
  if (r.ok === null) return '等待控制器响应'
  return r.ok ? r.why ?? '执行成功' : `执行失败：${r.why ?? '未返回原因'}`
}
