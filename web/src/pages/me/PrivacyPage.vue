<!-- 隐私政策 -->
<script setup lang="ts">
import SubPage from '../../components/SubPage.vue'

const parts = [
  ['收集的信息', '用户名、大棚运行数据、操作记录与农事记录。密码仅以哈希值保存，不存储明文。'],
  ['存储位置', '全部数据存储在用户自行部署的服务器上，不上传至第三方。'],
  ['本机数据', '登录状态与最近一次的数据保存在本机，供离线查看，退出登录时清除。'],
  ['数据共享', '仅在管理员启用群机器人推送后，报警内容经企业微信、钉钉或飞书的服务器发送至对应群聊。'],
  ['在线更新', 'APP 向所连接的服务器查询新版本；未设置服务器、服务器未提供或处于演示模式时，访问 GitHub 上的发布页。请求中不包含账号和大棚数据，GitHub 可获知本机的 IP 地址。可在“关于”页关闭自动更新。'],
  ['设备权限', '通知权限用于报警通知，安装应用权限仅用于更新本 APP，均可随时关闭。不访问位置、通讯录、相册、麦克风和摄像头。'],
  ['删除数据', '农事记录可由本人删除；成员账号与大棚数据由管理员删除。'],
]
</script>

<template>
  <SubPage title="隐私政策" up="/me">
    <dl class="sheet"><div v-for="[title, text] in parts" :key="title"><dt>{{ title }}</dt><dd>{{ text }}</dd></div></dl>
  </SubPage>
</template>

<style scoped>
dl { display: grid; padding-block: .5rem; }
dl div { display: grid; grid-template-columns: 9rem minmax(0, 1fr); gap: .125rem var(--s4); padding: var(--s4) 0; }
dl div + div { border-top: 1px solid var(--hair); }
dt { font-weight: 650; }
dd { color: var(--ink-2); max-width: 40rem; }
@media (max-width: 959px) { dl div { grid-template-columns: minmax(0, 1fr); } }
</style>
