/** 动画平滑工具 */

/** 小车位置每 0.2 s 更新一次，其间匀速插值，时长等于两次消息的间隔 */
export class Glide {
  private from: number
  private since = 0
  private span = 200
  constructor(private to: number) { this.from = to }

  aim(x: number, now: number) {
    this.from = this.at(now)
    this.to = x
    this.span = Math.min(600, Math.max(50, now - this.since))
    this.since = now
  }
  at(now: number) {
    return this.from + (this.to - this.from) * Math.min(1, (now - this.since) / this.span)
  }
}

/** 二阶平滑跟随，无超调。time 为响应时间 s */
export class Follow {
  v = 0
  constructor(public x: number, private time: number) {}

  step(target: number, dt: number) {
    const w = 2 / this.time, k = w * dt, e = 1 / (1 + k + 0.48 * k * k + 0.235 * k ** 3)
    const d = this.x - target, q = (this.v + w * d) * dt
    this.v = (this.v - w * q) * e
    return (this.x = target + (d + q) * e)
  }
  /** 跳过动画，直接到位 */
  jump(target: number) {
    this.v = 0
    return (this.x = target)
  }
}
