/** 返回键的目标页面，总览和登录页没有上级 */
export function above(path: string): string | null {
  if (path === '/' || path === '/login') return null
  const [, a, b, c] = path.split('/')
  if (a === 'me' && b) return '/me'
  return c ? `/${a}/${b}` : '/'
}

/** 将长文本分段，每段不超过 size，仅在换行处断开 */
export function* pieces(text: string, size: number) {
  for (let i = 0; i < text.length;) {
    const cut = i + size >= text.length ? text.length : text.lastIndexOf('\n', i + size - 1) + 1 || i + size, end = cut > i ? cut : i + size
    yield text.slice(i, end)
    i = end
  }
}
