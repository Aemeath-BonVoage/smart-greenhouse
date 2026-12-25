/** 返回键的目标页面，总览和登录页没有上级 */
export function above(path: string): string | null {
  if (path === '/' || path === '/login') return null
  const [, a, b, c] = path.split('/')
  if (a === 'me' && b) return '/me'
  return c ? `/${a}/${b}` : '/'
}

/** 将长文本分段，每段不超过 size。优先在换行处断开，单行过长时在行内断开，但不拆分占两个编码单元的字符 */
export function* pieces(text: string, size: number) {
  for (let i = 0; i < text.length;) {
    const cut = i + size >= text.length ? text.length : text.lastIndexOf('\n', i + size - 1) + 1, half = /[\uD800-\uDBFF]/.test(text[i + size - 1] ?? '')
    const end = cut > i ? cut : i + size - Number(half)
    yield text.slice(i, end)
    i = end
  }
}
