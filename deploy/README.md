# 局域网部署

本文说明在局域网内部署系统的步骤：大棚内安装控制器，同一网络中的一台常开电脑作为服务器。步骤 1、2、4 已在 Windows 上验证，未在 Linux 上测试；步骤 3 的烧录、联网与网络对时已在 ESP32 开发板上验证；RS485 总线以及实际的传感器和设备尚未测试。仅在本机演示时，直接运行根目录的 `demo.py`，无需以下配置。

| 文件 | 用途 |
|---|---|
| `mosquitto.conf` | 本机演示：仅监听本机，无需密码 |
| `board.conf` | 使用实物开发板演示：允许局域网连接，需要密码，由 `demo.py --board` 启用 |
| `real.conf` | 局域网部署：允许局域网连接，需要密码，消息队列持久化。系统联调测试使用该配置 |

## 步骤

1. **MQTT 服务器**。在本目录中设置密码，然后启动：

   ```powershell
   mosquitto_passwd -c passwords greenhouse
   ```
   ```powershell
   mosquitto -c real.conf
   ```

2. **后端**。MQTT 密码通过环境变量提供，`--address 0.0.0.0` 表示允许局域网访问：

   ```powershell
   $env:GH_MQTT_USER = 'greenhouse'
   ```
   ```powershell
   $env:GH_MQTT_PASSWORD = Read-Host '上一步设置的密码'
   ```
   ```powershell
   ..\server\target\release\greenhouse-server.exe --address 0.0.0.0 --data C:\greenhouse\greenhouse.db --web ..\web\dist
   ```

3. **控制器**。按[固件说明](../firmware/README.md#接入实际大棚)完成修改。另开一个窗口，进入本目录，重新设置步骤 2 中的两个环境变量，然后执行以下命令，将固件和出厂配置写入控制器：

   ```powershell
   python ..\firmware\esp.py flash --host 服务器地址
   ```

4. **客户端**。打开 `http://服务器地址:8080`，创建管理员账号。首个创建的账号为管理员，应在部署完成后立即创建。APP 中填写相同的服务器地址。

## 运维

- **网络安全**：客户端与控制器均使用未加密的 HTTP，仅适用于局域网，不能直接暴露到公网。需要外网访问时，应在后端前置 HTTPS，且不开放 1883 端口。使用 [Caddy](https://caddyserver.com/) 时的配置为 `域名 { reverse_proxy 127.0.0.1:8080 }`。
- **备份**：后端每天将数据库备份到同目录的 `backup` 文件夹，保留最近 7 份，建议定期复制到其他设备。
- **重置密码**：执行 `greenhouse-server --data 数据库路径 --reset 用户名`，输出新密码，后端无需停止。
- **APP 更新**：执行 `python web/apk.py` 后，`web/dist` 中包含更新文件，APP 连接服务器后自动更新，见[客户端说明](../web/README.md#打包-app)。
- **开机启动**：在 Windows“任务计划程序”中添加上述启动命令。
