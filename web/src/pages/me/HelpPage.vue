<!-- 使用帮助 -->
<script setup lang="ts">
import AppIcon, { type IconName } from '../../components/AppIcon.vue'
import SubPage from '../../components/SubPage.vue'

const topics: { icon: IconName; title: string; text: string[] }[] = [
  { icon: 'wet', title: '湿度校正值与读数', text: ['大号数字为湿度校正值，小号数字为传感器读数。', '湿度传感器长期使用后会产生漂移。巡检小车到各分区现场测量，据此估计传感器偏差；控制与报警均使用校正值。'] },
  { icon: 'bias', title: '传感器偏差处理', text: ['默认设置下，偏差在 3 %RH 以内时无需处理，超过 5 %RH 时报警并建议更换传感器。更换前，控制器继续按校正值控制。', '校准不能消除传感器自身的偏差。更换传感器后，控制器自动派小车现场校准，偏差恢复正常后报警自动结束。'] },
  { icon: 'control', title: '自动控制与手动控制', text: ['默认由控制器按设定计划自动调节。某台设备切换为手动后，其余设备仍为自动控制。', '手动控制可设置持续时间，到时自动恢复。选择“不限时”时，需点击“恢复自动”。', '棚温达到 35 ℃ 时，安全保护自动接管加热、风机、侧窗和补光；降至 5 ℃ 时，接管加热、风机和侧窗。期间这些设备不可手动控制。'] },
  { icon: 'bell', title: '报警处理', text: ['报警详情包含前后一小时的曲线和处理建议。', '点击“标为已处理”后，其他成员可看到处理人。指标恢复正常并保持 5 分钟后，报警自动结束。', '报警阈值与持续时间在“我的 → 报警设置”中调整。'] },
  { icon: 'offline', title: '断网运行', text: ['断网不影响大棚控制。控制器在本地独立运行，离线数据自动保存，网络恢复后补传。', '客户端离线时显示最近一次的数据，并在顶部标明数据时间。'] },
  { icon: 'car', title: '巡检小车', text: ['小车平时在充电点待命，由控制器按需派往各分区，在测点测量 3 分钟后返回。', '分区读数突变时，现场测量结果用于区分传感器故障与湿度实际变化。', '行驶中遇到障碍物时，自动停车等待。'] },
  { icon: 'house', title: '三维场景配色', text: ['分区底板颜色表示湿度，颜色越深湿度越高，红色表示超过报警阈值。', '灰色表示该分区传感器通信中断，显示的是中断前的数据。'] },
]
</script>

<template>
  <SubPage title="使用帮助" up="/me">
    <div class="list">
      <details v-for="(t, i) in topics" :key="t.title" :open="i === 0" name="help">
        <summary class="row"><AppIcon :name="t.icon" /><b>{{ t.title }}</b><AppIcon class="end" name="down" :size="18" /></summary>
        <div><p v-for="p in t.text" :key="p">{{ p }}</p></div>
      </details>
    </div>
  </SubPage>
</template>

<style scoped>
summary { cursor: pointer; list-style: none; transition: background var(--quick); }
summary::-webkit-details-marker { display: none; }
summary:hover { background: rgb(42 36 48 / .035); }
summary .end { transition: rotate var(--spring); }
[open] .end { rotate: 180deg; }
details > div { display: grid; gap: var(--s2); max-width: 44rem; padding: 0 1.25rem 1.125rem 3.375rem; color: var(--ink-2); }
details::details-content { height: 0; overflow: clip; transition: height 280ms cubic-bezier(.2, .8, .25, 1), content-visibility 280ms allow-discrete; }
details[open]::details-content { height: auto; }
@media (max-width: 959px) { details > div { padding-left: 1.25rem; } }
</style>
