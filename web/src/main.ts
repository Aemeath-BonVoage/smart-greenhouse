import { createPinia } from 'pinia'
import { createApp } from 'vue'
import App from './App.vue'
import './base.css'
import { router } from './router'
import { useSession } from './stores/session'

const app = createApp(App).use(createPinia())
await useSession().resume()                                      // 先恢复登录状态，再决定初始页面
app.use(router).mount('#app')
