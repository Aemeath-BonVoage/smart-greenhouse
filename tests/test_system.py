"""系统联调测试：固件、大棚仿真、MQTT 服务器和后端协同运行，通过 HTTP 接口模拟网页端操作。MQTT 使用局域网部署配置，启用密码认证。
固件默认在 QEMU 中运行，也可在实物开发板上运行，方法见 test_esp32.py

先编译固件和后端，再运行：python -m pytest tests/test_system.py -q
端口动态分配，不影响正在运行的演示，可并行执行多组测试
"""
import json
import secrets
import urllib.request
import numpy as np
import pytest
import esp
from plant import Plant
from test_esp32 import DATE, SLOW, Bench, free, program
from test_server import Rig


class House(Bench):
    """在 Bench 的基础上增加后端。web 模拟网页端发出的请求"""
    def __init__(self, folder, plant):
        rig = Rig(folder, port=free(), http=free(), real=True)
        rig.open()
        super().__init__(folder, plant, rig=rig)
        self.get = rig.get

    def start(self):
        """上电，并等待控制器、小车和大棚仿真全部在线"""
        self.on()
        self.wait(lambda: self.get('state')['online'] == dict(esp32=True, car=True, sim=True))

    def web(self, **command):
        """模拟网页端下发一条指令，并等待控制器响应"""
        code, r = self.rig.call('commands', command)
        assert code == 200, r
        d = self.wait(lambda: next((c for c in self.get('commands') if c['id'] == r['id'] and c['ok'] is not None), None), 5)
        return d['ok'], d['why']

    def seen(self, t):
        """等待后端收到 t 时刻的状态，并返回最新状态"""
        self.wait(lambda: (self.get('state')['state'] or {}).get('t', 0) >= t)
        return self.get('state')['state']

    def whole(self, minutes):
        """等待后端收齐前 minutes 分钟的数据，返回 1 区的历史曲线。控制器优先发送实时状态，缺失数据随后续传，因此需要等待"""
        def got():
            h = self.get(f'history?zone=1&from={DATE}&to={DATE + minutes - 1}')
            return h if len(h['t']) == minutes and None not in h['RH'] else None
        return self.wait(got, 40)

    def alarms(self, kind):
        return [a for a in self.get('alarms') if a['kind'] == kind]


@pytest.fixture
def house(tmp_path, monkeypatch):
    monkeypatch.setenv('GH_MQTT_USER', 'greenhouse')
    monkeypatch.setenv('GH_MQTT_PASSWORD', secrets.token_hex(8))
    h = House(tmp_path, Plant(3, days=6, faults=False, base=DATE))
    try:
        h.start()
        yield h
    finally:
        h.close()


def test_a_normal_day(house):
    """小车对四个分区各校准一次，事件、历史曲线和日报均可查询；修改设定计划和启用定时手动后，被控对象随之响应"""
    house.run(120)
    h = house.whole(120)
    assert {e['zone'] for e in house.get('events') if e['type'] == 'check'} == {1, 2, 3, 4}
    assert house.get('state')['info']['version'] == '1.0.3'
    assert max(abs(a - b) for a, b in zip(h['RHfix'][-20:], h['truth']['RH'][-20:])) < 3
    day, = house.get(f'days?from={DATE // 1440}&to={DATE // 1440}')
    assert day['zones'][0]['minutes'] in (120, 121) and 0.5 < day['zones'][0]['hours'][0] < 2

    assert house.web(type='plan', plan=[[0, 16, 95]]) == (False, '湿度设定须在 60～90 % 之间')
    assert house.web(type='plan', plan=[[0, 16, 84], [130, 18, 78]]) == (True, None)
    assert house.web(type='device', zone=2, device='lamp', value=1, minutes=60) == (True, None)
    rh = house.run(50)
    s = house.seen(DATE + 169)
    assert s['set'] == dict(T=18, RH=78) and s['zones'][1]['manual'] == 64 and 0 < s['zones'][1]['left'][6] < 15
    rh = house.run(120)
    assert abs(rh[-60:].mean() - 78) < 1.5 and abs(house.world.plant.truth['T'].mean() - 18) < 1 and house.world.slaves.u[1, 6] == 0


def test_a_wrong_hand(house):
    """误操作：加热全开、风机和侧窗全关且无人处理。先触发高温报警，35 ℃ 时控制器启动安全保护，温度不再上升；恢复自动控制后报警全部解除"""
    house.run(5)
    for z in range(1, 5):
        for device, value in (('heat', 1), ('fan', 0), ('window', 0)):
            assert house.web(type='device', zone=z, device=device, value=value)[0]
    T = []
    for _ in range(12):
        house.run(60)
        T.append(house.world.plant.truth['T'].max())
        if house.alarms('guard'):
            break
    house.run(60)
    assert max(T) > 33 and house.world.plant.truth['T'].max() < 36.5
    assert house.alarms('hot') and house.alarms('guard')
    assert house.web(type='auto') == (True, None)
    house.run(180)
    house.seen(house.world.plant.t - 1)
    assert all(a['end'] for a in house.alarms('hot') + house.alarms('guard'))
    assert np.abs(house.world.plant.truth['T'] - 16.1).max() < 3


def test_everything_falls_over(house):
    """服务器掉电（MQTT 服务器和后端同时终止），随后 ESP32 掉电重启：控制正常；全部恢复后，期间的数据完整无缺"""
    house.run(60)
    house.whole(61)                                                      # 等待此前的数据全部入库，MQTT 服务器已确认但尚未转交后端的消息会随掉电丢失
    house.rig.kill('server'), house.rig.kill('broker')
    house.world.slaves.mute[4] = DATE + 90
    house.run(40)
    house.off()
    house.on()
    rh = house.run(40)
    assert house.late == [] and np.abs(rh - 84).max() < 3
    house.rig.broker(), house.rig.server()
    house.wait(lambda: house.get('state')['online'] == dict(esp32=True, car=True, sim=True))
    house.whole(140)
    assert {'boot', 'lost', 'found'} <= {e['type'] for e in house.get('events')}


def test_update_from_web(house):
    """通过网页端接口上传固件并发起升级：控制器升级至新版本，操作记录中包含固件上传和升级"""
    house.run(30)
    r = urllib.request.Request(f'http://127.0.0.1:{house.rig.http}/api/firmware', esp.renumber(program(), '1.1.0'),
                               {'Authorization': f'Bearer {house.rig.token}', 'Content-Type': 'application/octet-stream'})
    with urllib.request.urlopen(r, timeout=20) as a:
        assert json.loads(a.read())['version'] == '1.1.0'
    assert house.web(type='update') == (True, None)
    house.wait(lambda: (house.get('state')['info'] or {}).get('version') == '1.1.0', SLOW)
    house.wait(lambda: any(e['type'] == 'update' and e['ok'] for e in house.get('events')), 90)
    assert {'update', 'firmware'} <= {c['command']['type'] for c in house.get('commands')}
    house.late = []
    house.run(10)
    assert house.late == []
