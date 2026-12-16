# NI USRP-2900 收发与中频频谱

适用于 Windows x64 和 NI USRP-2900（Ettus B200）。程序使用 UHD、Tkinter、NumPy 和 SciPy。打开窗口不会发射信号。

## 安装与启动

1. 安装 [Ettus UHD 4.11.0.0](https://files.ettus.com/manual/page_install_binary.html) 的 Windows x64 驱动及固件。Python 包需要与本机 UHD 版本匹配。
2. 在 Anaconda Prompt 中进入本目录，执行以下命令。已有同名环境且依赖已安装时，跳过第一行。

```bat
conda env create -f environment.yml
conda activate usrp
python usrp_rx.py
```

也可双击 `start_usrp.cmd`。默认自动选择唯一的 B200 系列设备。若有多台，在启动前用 `uhd_find_devices.exe` 查找序列号，再执行 `set USRP_SERIAL=你的设备序列号`。

## 接线与频率

| 路径 | 默认设置 |
| --- | --- |
| TX/RX → 发射天线 | 2450 MHz |
| 外部信号源 → 混频器本振输入 | 1450 MHz，由外部信号源设置 |
| 接收天线 → 外部混频器 → RX2 | 1000 MHz 中频 |

默认取差频，2450 − 1450 = 1000 MHz。若 RX2 直接接收天线且没有混频器，接收本机信号时把两个中心频率都设为 2450 MHz。界面中的外部本振值只作参考。频谱显示 RX2 端的实际频率，纵轴为 dBFS，未校准为 dBm。

**请勿将 TX/RX 与 RX2 直接用线缆相连。** 连接外部中频输出前，确认 RX2 总输入低于 −15 dBm。使用 USB 2.0 时按[官方硬件手册](https://files.ettus.com/manual/page_usrp_b200.html)提供额外供电。仅在获准的环境和频率范围内发射。

## 操作

- 设置 TX、RX2 中心频率（MHz），选择“双天线收发”“仅接收”或“仅发射”。三种模式均持续显示 RX2 频谱。“仅发射”关闭文字解调，保持频谱监测。
- 选择“单频连续波”观察载波，或选“循环文字”“文字单次”发送 2-FSK 消息。单次发送 3 帧，每条消息最多 512 个 UTF-8 字节。消息未加密。
- 点击“开始发射”并确认后才会发射。“停止发射”保留频谱监测，“全部停止”释放设备。修改频率或切换波形前请先停止发射。
- 接收采样率为 1 MS/s，FFT 为 1024 点。解调器按 31.25 kbit/s、频偏 ±62.5 kHz 搜索同步字并校验 CRC-32。
