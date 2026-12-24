/** 保存文本文件：网页端下载，APP 中调用系统分享 */
import { inApp } from './app'

export async function saveText(name: string, text: string): Promise<void> {
  if (inApp()) return (await import('./phone')).share(name, text)
  const a = document.createElement('a')
  a.href = URL.createObjectURL(new Blob([text], { type: 'text/csv' }))
  a.download = name
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 1000)
}
