import { createRouter, createWebHashHistory, type RouteRecordRaw } from 'vue-router'
import ControlPage from './pages/ControlPage.vue'
import DataPage from './pages/DataPage.vue'
import CurvesTab from './pages/data/CurvesTab.vue'
import DaysTab from './pages/data/DaysTab.vue'
import NotesTab from './pages/data/NotesTab.vue'
import LoginPage from './pages/LoginPage.vue'
import MePage from './pages/MePage.vue'
import AboutPage from './pages/me/AboutPage.vue'
import AccountPage from './pages/me/AccountPage.vue'
import ControllerPage from './pages/me/ControllerPage.vue'
import DeskPage from './pages/me/DeskPage.vue'
import HelpPage from './pages/me/HelpPage.vue'
import HousePage from './pages/me/HousePage.vue'
import MembersPage from './pages/me/MembersPage.vue'
import NotifyPage from './pages/me/NotifyPage.vue'
import PrivacyPage from './pages/me/PrivacyPage.vue'
import RulesPage from './pages/me/RulesPage.vue'
import SensorsPage from './pages/me/SensorsPage.vue'
import MessagesPage from './pages/MessagesPage.vue'
import ActionsTab from './pages/messages/ActionsTab.vue'
import AlarmsTab from './pages/messages/AlarmsTab.vue'
import EventsTab from './pages/messages/EventsTab.vue'
import OverviewPage from './pages/OverviewPage.vue'
import { useHouse } from './stores/house'
import { useSession } from './stores/session'
import { wide } from './lib/wide'

const page = (path: string, component: RouteRecordRaw['component'], title: string) => ({ path, component, meta: { title } }) as RouteRecordRaw

/** 使用 hash 路由，后端与 APP 无需为各页面单独配置 */
export const router = createRouter({
  history: createWebHashHistory(),
  routes: [
    page('/login', LoginPage, '登录'),
    page('/', OverviewPage, '总览'),
    { path: '/messages', component: MessagesPage, redirect: '/messages/alarms', children: [page('alarms/:id?', AlarmsTab, '报警'), page('events', EventsTab, '事件'), page('actions', ActionsTab, '操作记录')] },
    page('/control', ControlPage, '控制'),
    { path: '/data', component: DataPage, redirect: '/data/curves', children: [page('curves', CurvesTab, '曲线'), page('days', DaysTab, '日报'), page('notes', NotesTab, '农事记录')] },
    { path: '/me', component: MePage, meta: { title: '我的' }, children: [
      page('house', HousePage, '大棚资料'), page('sensors', SensorsPage, '传感器状态'), page('controller', ControllerPage, '控制器'), page('rules', RulesPage, '报警设置'),
      page('notify', NotifyPage, '通知设置'), page('members', MembersPage, '成员'), page('account', AccountPage, '修改密码'), page('help', HelpPage, '使用帮助'),
      page('privacy', PrivacyPage, '隐私政策'), page('about', AboutPage, '关于'), page('desk', DeskPage, '仿真控制台'),
    ] },
    { path: '/:other(.*)', redirect: '/' },
  ],
})

router.beforeEach(to => {
  const { inside } = useSession()
  if (!inside && to.path !== '/login') return '/login'
  if (inside && to.path === '/login') return '/'
  const { house, ...query } = to.query
  if (house) {                                                   // 由系统通知打开，切换至报警所属的大棚
    useHouse().pick(String(house))
    return { path: to.path, query, replace: location.hash === `#${to.fullPath}` }            // 替换地址栏中带 house 的记录，否则返回时会再次重定向
  }
  if (to.path === '/me' && wide.value) return '/me/house'               // 宽屏右侧内容区不留空
})
router.afterEach(to => { document.title = `${to.meta.title} - 智慧大棚` })
