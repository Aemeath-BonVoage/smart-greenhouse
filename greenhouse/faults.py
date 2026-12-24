"""故障注入试验：QEMU 中的 ESP32 依次经历任务阻塞、断网和掉电，全过程记录供绘图使用。
用法：python faults.py，约 4 min，结果写入 results/faults.json。

先由电脑端控制器（pc.py）运行一天，凌晨由 ESP32 接管，此时需要加热，补光灯均关闭。所用固件与看门狗测试相同：
仿真时间每满 90 min，控制任务进入死循环，其余与正式固件一致。任务阻塞和掉电期间大棚仿真继续推进，设备保持原开度。
"""
import sys
import threading
import time
from pathlib import Path
from tempfile import TemporaryDirectory
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tests'), str(ROOT / 'firmware')]
import esp                                                               # noqa: E402
from experiments import save                                             # noqa: E402
from pc import history                                                   # noqa: E402
from test_esp32 import DATE, HANG, Bench                                 # noqa: E402

START, END = 40, 4 * 60 + 15                                             # 记录的起止时刻 min；任务阻塞发生于 1:30 和 3:00
CUT, OFF, DARK, BACK = 2 * 60, 2 * 60 + 30, 5, 3 * 60 + 30               # 断网时刻、掉电时刻、掉电时长、网络恢复时刻，min


class Recorder(Bench):
    """附加记录：实时送达与续传的分钟数据，以及最后一条消息、最后一条续传消息的到达时刻"""
    def listen(self):
        super().listen()
        self.live, self.past, self.last, self.filled = set(), set(), time.monotonic(), 0.0

        class Heard(list):
            def append(heard, m):
                super().append(m)
                if m[0] in ('state', 'past'):
                    (self.live if m[0] == 'state' else self.past).add(m[1]['t'] - DATE)
                    self.last = time.monotonic()
                    self.filled = self.last if m[0] == 'past' else self.filled
        self.heard = Heard()


def main():
    esp.build(HANG, hang=90)
    old = history(seed=3, days=1, until=START, today=DATE, story=[])
    with TemporaryDirectory(dir=esp.WORK) as tmp:
        b, back, rows = Recorder(Path(tmp), old['plant'], work=HANG), [], []
        b.world.slaves.u[:] = old['u']

        def again():
            back.append(time.monotonic())
            threading.Thread(target=b.rig.broker).start()                # MQTT 服务器启动需 1～2 s，在独立线程中执行，使总线保持响应
        todo = {CUT: lambda: b.rig.kill('broker'), OFF: b.off, OFF + DARK: b.power, BACK: again}

        def each():
            p = b.world.plant
            rows.append([p.t - DATE, *np.round(p.truth['RH'], 2), *np.round(b.world.slaves.u[:, :2].mean(0), 3)])
            todo.get(p.t - DATE, int)()
        try:
            b.on(erase=True, learned=old['learned'])
            first = b.world.plant.t - DATE
            b.run(END - first, each, speed=1.5)
            b.wait(lambda: time.monotonic() > b.last + 3)                # 3 s 内无新消息视为续传完成
            boots = [[e['t'] - DATE, e['reason']] for e in b.events('boot')]
        finally:
            b.rig.close()
    late, dead = sorted(b.past - b.live), [t - DATE for t in b.late]
    lost = [t for t in range(first, END) if t not in b.live | b.past]
    fill = b.filled - back[0]
    save('faults.json', dict(note='时间均为当日的分钟数。rows 每行 1 min：时间，4 个分区的实际湿度 %，加热、风机的平均开度。dead 为控制器未响应的分钟；'
                                  'live 为实时送达服务器的分钟，late 为续传的分钟，lost 为缺失的分钟；fill 为网络恢复至续传完成的时间 s',
                             cut=CUT, off=OFF, dark=DARK, back=BACK, boots=boots, dead=dead, live=sorted(b.live), late=late, lost=lost, fill=round(fill, 1), rows=np.array(rows, float).tolist()))
    print(f'共仿真 {len(rows)} 分钟，其中 {len(dead)} 分钟控制器未响应，续传 {len(late)} 分钟，缺失 {lost}，重启记录 {boots}')


if __name__ == '__main__':
    main()
