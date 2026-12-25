# 网页端与 Android APP

基于 Vue 3 和 TypeScript，三维场景使用 three.js，图表与界面组件为自行实现。网页端与 APP 共用一套代码，APP 由 Capacitor 打包。

## 开发

```powershell
pnpm --dir web install --frozen-lockfile
```

| 命令 | 用途 |
|---|---|
| `pnpm --dir web dev` | 启动开发服务器 `http://localhost:5173`，接口转发到本机 8080 端口的后端 |
| `pnpm --dir web test` | 运行单元测试 |
| `pnpm --dir web build` | 类型检查并构建到 `web/dist`，由后端直接提供访问 |

没有后端时，在登录页选择“演示模式”，播放 `public/demo.json` 中的仿真录像。录像由 `python greenhouse/record.py` 生成，重新录制后应运行单元测试。

## 打包 APP

```powershell
python web/apk.py
```

需要 JDK 21 和 Android SDK，路径在根目录的 `local.json` 中配置，首次执行时下载构建依赖。生成的安装包为根目录的 `智慧大棚.apk`，最低支持 Android 8.0，系统 WebView 版本不低于 114，使用调试密钥签名；正式发布时应更换为独立密钥。已构建的安装包见 [Releases](https://github.com/Aemeath-BonVoage/smart-greenhouse/releases/latest)。

- 首次启动时填写服务器地址，手机与服务器须处于同一网络。
- 局域网内的后端通常没有证书，因此应用允许明文 HTTP。
- 从 target SDK 37 开始，访问局域网需要申请 `ACCESS_LOCAL_NETWORK` 权限；当前 target SDK 为 35，不受影响。

## 目录

| 路径 | 内容 |
|---|---|
| `src/types.ts` | 接口数据结构，与[通信协议](../docs/protocol.md)一致 |
| `src/data/` | 数据源。`live.ts` 连接后端，`demo.ts` 播放录像，均实现 `source.ts` 定义的接口 |
| `src/stores/` | 全局状态：大棚数据、登录会话、报警提醒、总览视图、固件升级 |
| `src/lib/` | 时间与单位、报警规则、设定计划、用量统计、界面文字，以及 APP 的原生功能适配 |
| `src/scene/` | 三维场景 |
| `src/pages/`、`src/components/` | 页面与组件，颜色、字号和圆角统一在 `src/base.css` 中定义 |
| `android/` | Android 工程 |
| `tests/` | 单元测试，覆盖数据处理与状态管理 |
