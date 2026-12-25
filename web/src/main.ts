import { createPinia } from 'pinia'
import { createApp } from 'vue'
import App from './App.vue'
import './base.css'
import { inApp } from './lib/app'
import { router } from './router'
import { useSession } from './stores/session'

if (!inApp() || !await (await import('./lib/update')).boot()) {  // APP 存在已下载的新版本时，直接切换
  const app = createApp(App).use(createPinia())
  await useSession().resume()                                    // 先恢复登录状态，再决定初始页面
  app.use(router).mount('#app')
}
