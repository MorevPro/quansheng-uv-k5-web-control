# Quansheng UV-K5 网页控制台

[English](README.md) · [Русский](README.ru.md) · [Français](README.fr.md) · [Deutsch](README.de.md) · [中文](README.zh.md) · [Español](README.es.md)

## 主要功能

在浏览器中控制 Quansheng UV-K5。控制台显示电台屏幕、键盘和信号强度。

- **频率列表。** 单击即可调谐，可按频率或名称排序并保存收藏。操作员可以编辑共享列表。
- **扫描。** 扫描频率列表时，在第一个检测到信号活动的信道上停止。可用频谱分析仪和瀑布图查看频段。
- **接收 (RX)。** 实时收听，并在支持录音的浏览器中保存接收音频。
- **发射 (TX)。** 操作员可以远程使用电台键盘和更改设置。连接并启用发射音频通路后，按住 PTT 即可通过浏览器麦克风讲话。普通用户可以收听、从列表调谐和扫描列表。

![操作员界面，显示电台屏幕、频谱、瀑布图、频率列表和 PTT 按钮](assets/operator-panel.png)

## 在 UV-K5 V1 上使用 SI4732 接收广播

已加装 SI4732 模块的 UV-K5 V1 可使用 [Dock 0.32.21x](https://github.com/MorevPro/quansheng-dock-fw)。操作员可以在 **SI4732** 面板中输入频率，也可以从频率列表中选择电台。切换接收机时，网页会继续完整显示 128 × 64 像素的 LCD 画面。

| 波段 | 模式 | 步进 | 面板输入示例（kHz） |
|---|---|---|---|
| 长波、中波和短波 · 150–30 000 kHz | AM | 1 kHz | `153`、`1413`、`5990` |
| 单边带 · 150–30 000 kHz | USB、LSB | 1 kHz | USB `14250`、LSB `7100` |
| 调频广播 · 64–108 MHz | WFM | 10 kHz | `90300`、`101500` |

面板以 **kHz** 为单位，频率列表的 **+** 窗口以 **MHz** 为单位。例如，收听 90.3 MHz 时，选择 WFM，在面板输入 `90300`，或在列表中保存 `90.3`。低于 18 MHz 的频率以及 LSB 和 WFM 模式会自动使用 SI4732。在 18–30 MHz 范围内使用 AM 或 USB 时，请勾选 **SI4732**。接收 WFM 需要接好模块的 FM 天线输入端。

SI4732 调谐和接收期间会锁定 PTT。按 **VHF/UHF** 返回 BK4819，即可使用窄带 FM、频谱分析仪、列表扫描和 Scan AI。在 VFO 模式下，短按 **1** 输入数字，按住 **1 BAND** 至少 0.4 秒后松开可切换主接收机的波段。

可以按电台名称或频率（MHz、kHz）搜索，并组合使用波段和地区筛选条件。**按时间表正在播出 · 俄语** 依据 [B26](https://muromdx.com/resources/radioveshchanie-na-russkom-yazyke) 俄语广播时间表，采用 UTC 时间，有效期为 2026 年 10 月 25 日至 2027 年 3 月 27 日。列表收录了莫斯科调频广播、欧洲电台和中国国际广播电台（CRI）的 40 个频率。关闭时间筛选即可查看本地调频和没有时间表的条目。

在一台 UV-K5 V1 上验证了表中的七个频率，芯片均返回了正确的调谐频率。LCD 画面传输正常，无需重启即可返回 VHF/UHF。尚未验证各电台的收听清晰度及实体 PTT 按键的锁定效果。

## 连接硬件

将 Quansheng UV-K5 通过兼容的 3.3 V USB 转 UART 适配器连接到 Linux 电脑，波特率设为 38 400。UART 负责传输控制指令和屏幕数据。接收音频时，将电台扬声器输出经适当衰减接到 ALSA 声卡输入。发送音频时，用独立的音频线将声卡输出接到电台麦克风输入。

未改装的电台可使用 [Dock 0.32.21q](https://github.com/nicsure/quansheng-dock-fw/releases/tag/0.32.21q)。该版本中的 SI4732 条目仅供查阅。[Quansheng Dock](https://github.com/nicsure/QuanshengDock) 是原版桌面控制程序，也是通信协议的参考。

### 接线图

[![电脑声卡和 USB–UART 与 UV-K5 V1 的 2.5 mm 和 3.5 mm TRS 插头接线图](assets/scheme-quansheng-pc.png)](assets/scheme-quansheng-pc.png)

图中虚线框内的 R3/R4 分压器仅用于 5 V TXD 信号。使用 3.3 V TTL 适配器时，将 TXD 直接接到 UART RX。点击图片可查看原图。

适配器的电源引脚和电台 3.5 mm 插头的尖端保持悬空。3.5 mm 插头的套筒接 UART RX，2.5 mm 插头的套筒是公共地。请核对声卡输入的引脚定义，并从较低的音频电平开始。

## 软件模块

- [audio-server.mjs](audio-server.mjs) 是主程序。Node.js 负责登录、提供网页并向 Python 串口桥发送指令。FFmpeg 负责接收音频流，并在启用 PTT 时处理麦克风音频。
- [dock_bridge.py](dock_bridge.py) 发送电台指令并读取屏幕和频谱。默认通过 USB 直接连接，也可使用本地 [QDNH](https://github.com/nicsure/QDNH) 串口服务。
- [control.html](control.html) 是浏览器界面，包含电台屏幕、音频控制、频率列表和瀑布图。

## 网页开发

修改界面和翻译请编辑 `control.html`。修改服务器请编辑 `audio-server.mjs`，修改电台指令请编辑 `dock_bridge.py`。无需安装 npm 依赖，也不需要构建。请在装有 Node.js、Python 3 和 FFmpeg 的 Linux 上，从仓库目录运行以下命令。

```sh
node --check audio-server.mjs
python3 -m py_compile dock_bridge.py
mkdir -p .local-state
STATE_DIRECTORY="$PWD/.local-state" CONTROL_PASSWORD=operator-demo USER_PASSWORD=user-demo node audio-server.mjs
```

打开[本地状态页](http://127.0.0.1:8090/healthz)检查服务。浏览器登录和麦克风测试需要使用 HTTPS。示例密码仅供本地测试。

## Linux 部署

在 Debian 或 Ubuntu 上，从仓库目录运行这些命令。首次安装时创建服务账户和配置文件。更新时保留现有的 `/etc/sdr-control.env`，并跳过创建账户和配置文件的命令。

```sh
sudo apt install nodejs python3 ffmpeg alsa-utils nginx
sudo useradd --system --home-dir /opt/sdr-audio --shell /usr/sbin/nologin sdr-audio
sudo install -d /opt/sdr-audio
sudo install -m 0600 sdr-control.env.example /etc/sdr-control.env
sudoedit /etc/sdr-control.env
sudo install -m 0644 audio-server.mjs scan-ai.mjs control.html tx-worklet.js dock_bridge.py frequency-presets.json /opt/sdr-audio/
sudo install -m 0644 sdr-audio.service /etc/systemd/system/
sudo sync -f /opt/sdr-audio
sudo systemctl daemon-reload
sudo systemctl enable sdr-audio
sudo systemctl restart sdr-audio
```

分别为操作员和用户设置不同的密码 `CONTROL_PASSWORD` 和 `USER_PASSWORD`。使用 `SERIAL_DEVICE=auto` 时，服务器会查找唯一的 USB 串口设备，并在设备重新插入后重连。如果存在多个串口设备，请手动指定端口。用 `arecord -L` 和 `aplay -L` 查看音频设备。

参考 [Nginx 示例配置](nginx.example.conf)，将 HTTPS 请求转发给 `127.0.0.1:8090`。设置域名和证书路径，然后运行 `sudo nginx -t` 和 `sudo systemctl reload nginx`。用 `curl http://127.0.0.1:8090/healthz` 检查服务。字段 `online` 表示电台连接状态，`audio` 表示接收音频流状态。

打开站点首页并输入其中一个密码。操作员可以控制电台和编辑共享列表。用户可以收听、切换频率、扫描列表，并在浏览器中管理收藏。普通用户无法使用 PTT 按钮。操作员使用 PTT 前，应连接发射音频线，设置 `TX_ALSA_DEVICE` 和 `TX_ENABLED=1`，并授予浏览器麦克风权限。UV-K5 扫描频谱时会暂时中断接收音频。

如需使用 QDNH，请使用 [qdnh.service](qdnh.service)、[start-qdnh.py](start-qdnh.py) 和 [systemd 补充配置](sdr-audio-qdnh.conf)。分别将 QDNH 和 .NET 运行时安装到 `/opt/qdnh/app/` 和 `/opt/qdnh/dotnet/`，把启动脚本放到 `/opt/qdnh/`，并在 `SERIAL_DEVICE` 中指定端口。将服务文件安装到 `/etc/systemd/system/`，将补充配置放到 `/etc/systemd/system/sdr-audio.service.d/`。然后重新加载 systemd 并重启网页控制台。

## 频率列表

[frequency-presets.json](frequency-presets.json) 提供 VHF、UHF、CB 和 SI4732 的初始频率列表，包含编号的 LPD、PMR 信道，以及 CB C 组的 40 个信道。信道名称保留原文。共享列表的修改保存在 `/var/lib/sdr-audio/frequencies.json`。列表扫描遇到第一个检测到信号的信道时停止。
