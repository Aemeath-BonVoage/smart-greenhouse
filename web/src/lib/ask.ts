/** 执行影响作物或难以撤销的操作前要求确认 */
import { shallowRef } from 'vue'

export interface Question { title: string; text: string; yes: string; bad?: boolean }
export const question = shallowRef<(Question & { answer(yes: boolean): void }) | null>(null)

export const ask = (q: Question) => new Promise<boolean>(done => {
  question.value = { ...q, answer(yes) { question.value = null; done(yes) } }
})
