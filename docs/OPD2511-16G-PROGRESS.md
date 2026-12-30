# OPD2511 16 + 512 GB 适配进度

更新于 2026-12-30 · [项目首页](../README.md) · [本机操作与恢复](../tools/opd2511_16g/README.md)

## 这台设备能做什么

国行 OPPO Pad 5 Pro（OPD2511 / OP6546L1，SM8850P）已在 macOS 27.3（26C5035r）下显示菜单栏和 Dock，可用触控流畅打开、关闭苹果菜单。日常仍从 A 槽启动 ColorOS。最后一次由使用者手动重启回 ColorOS。长时间运行、稳定唤醒和数据持久化均没有通过验证。

**推荐复现桌面用 `gpu-meter`，复现按键用 `io-buttons`。** 两者都走纯 GPU 传帧，保留八核和 NT36536 触控。每次从 Mac 临时引导，当前配置在内核启动约 900 秒后请求重启。桌面加载耗时包含在这 900 秒内。

## 进展与证据

| 环节 | 已验证 | 限制 |
| --- | --- | --- |
| ColorOS 备份 | 本地核验 232 项，含 107 份系统与固件镜像、6 组主备 GPT 和 A/B super 元数据 | 不含应用和个人文件。仅在虚拟磁盘做过 GPT 回滚，未做整机还原。 |
| 分区与系统卷 | 调整后核验 11 个 GPT 相关块。原厂恢复模式已重建用户数据区。独立 `unixnu` 占 96 GiB，16.27 GiB 系统卷的 33 段 Fastboot 写入均返回成功 | 原用户数据已清除。没有对整个实机分区做逐字节回读。 |
| XNU 与存储 | 真机通过启动自检、UFS 链路检测和 `GPT PASS`。缺少目标分区时出现 `NO TARGET GPT` 并退出 | 系统包仅允许读取校验范围内的系统卷。临时 Data 的修改页和索引合计上限 1 GiB，重启后丢失。 |
| CPU 与图形 | 八核对照包显示 `CPU 8`。修正 arm64e 回调后实机显示 `GPU 10 METAL 1`，后续纯 GPU 包进入桌面 | 使用 GOP 和 60 Hz 软件定时。未启用 DPU 直出，未测持续帧率和功耗。 |
| 触控 | 横屏、USB-C 朝右，点按和滑动有响应，菜单可开关 | 双指数据包与抬起逻辑经过主机测试，系统手势及其他方向待测。 |
| 回退 | 早期定时包曾自动回到 ColorOS A 槽。最新一轮由使用者确认手动重启 | 没有把手动返回、Fastboot 接受镜像或模拟器重启计为新包的定时回退实测。 |

## 哪些改动使桌面可用

1. **存储**。16 + 512 GB 的内存布局不同。旧 UFS 地址未通过检查，改由 EFI 每次核验并预留 `0xc5000000` 的 128 KiB 区域。读取前检查链路状态。根卷只读，Data 改动写入内存，解决无持久后端时的写入失败。
2. **图形**。Adreno 的 C 与 C++ 调用约定曾不一致。采用 XNU 的内核 C 编译参数后，实机通过 GPU 自检并注册 Metal。八核对照确认处理器上线，但用 CPU 传帧的触控诊断版曾约 3 秒才增加一次帧号。
3. **传帧**。NativeMetal 客户端支持 BGRA8、线性和已编码 RGBA16F，复用至多四个源缓冲区映射。GPU 报告完成后再释放当前帧。缓存版实机确认触控和菜单流畅。绿色数字为帧序号末四位，黄色 `5` 仅表示上一帧处理约 5 毫秒，无法据此推算持续帧率。

## 最近的配置对照

| 配置 | 验证方式 | 结果 |
| --- | --- | --- |
| `gpu-meter` | 真机 | 完整桌面、流畅触控，保留帧计数。 |
| `gpu-cache` | 离线 | 与上行共用内核及插件，隐藏计数。未单独上机。 |
| `io-keys` | 真机 | 同时启用按键和背光，去掉计数。超过 6 分钟仍只有壁纸，无触控响应。 |
| `io-buttons` | 真机 | 关闭背光控制，恢复计数。菜单与触控正常。音量条出现但格数不变，长按电源键弹出关机菜单。 |
| `io-panel` | 真机 | 新按键逻辑与启动时背光控制。白字后面板亮着但画面全黑，约 408 秒后手动回 Fastboot。 |
| `io-lock` | 真机 | 同一内核关闭背光控制。先黑屏并有帧号，随后进入桌面。短按电源键只闪一下，点苹果菜单中的“锁定屏幕”成功。 |
| `io-late` | 离线 | 延迟接管双 KTZ8869，保留按键和帧号。滑块是否能改变实际亮度待测。 |
| `io-wifi` | 离线 | 独立无线配置，含本机 Peach 固件和原生网络客户端。尚未实测扫描、关联或联网。 |
| `io-live` | 离线 | 合并延迟背光和无线。仅在两种独立配置验证后考虑上机。 |

两款早期背光包都曾停滞，关闭背光控制时也出现过持续数分钟的黑色背景。现有证据不足以把黑屏归因于背光芯片。使用者已确认系统菜单可以锁屏，下一步可独立排查实体键生成的 Control + Command + Q 按下和释放时序。

## 下一轮验证

1. 先用 `io-late`。进入桌面后点开苹果菜单，观察帧号，再把控制中心亮度下调一小格并调回。分别记录滑块和实际屏幕亮度。首次不要调到最低。
2. 单独测试 `io-wifi`，先确认桌面与触控，再观察无线接口和网络列表。无须在仓库中保存 SSID 或密码。未确认扫描前不把固件装载视为联网成功。
3. 另行验证实体键短按与长按的区分。当前启动包不启用声音。休眠唤醒、蓝牙、USB 外设、扬声器、麦克风、摄像头、充电和电池读数、传感器、键盘底座、视频硬解和硬件高刷均未在此版确认可用。

## 参考项目与版本

直接上游是 **[ly666hhh/Mac27-for-OPPOpad5pro](https://github.com/ly666hhh/Mac27-for-OPPOpad5pro)**，基于 [8936e6c](https://github.com/ly666hhh/Mac27-for-OPPOpad5pro/commit/8936e6cbc24f44dc9c8bb15bc93ba86bfb665071) 的 Phase 6/7 脚本、补丁和移植记录继续开发。上游的 12 + 256 GB 成果与本页的 16 + 512 GB 实测分开记录。原作者的[项目介绍和致谢](../README.upstream.md)完整保留。

| 项目与固定版本 | 使用范围 |
| --- | --- |
| [zhangxucheng018/uefi-opd2511](https://github.com/zhangxucheng018/uefi-opd2511) `85b8a99` | 本地 UEFI 诊断构建基础，应用本机内存与设备树调整 |
| [UniXNU/UniXNU](https://github.com/UniXNU/UniXNU) `5bb4488`、[DarwinBoot](https://github.com/UniXNU/DarwinBoot) `f4fda81` | 构建工具、XNU 和引导内存约束 |
| [UniXNU-iceland](https://github.com/UniXNU/UniXNU-iceland) `4600ec2`、[UniXNU-sheng](https://github.com/UniXNU/UniXNU-sheng) `632d260` | 板级驱动、外设和内核适配参考 |
| [RamBlock](https://github.com/UniXNU/RamBlock) `847e720`、[GopFramebuffer](https://github.com/UniXNU/GopFramebuffer) `46de784` | 临时 Data 和显示队列 |
| [NativeMetal](https://github.com/UniXNU/NativeMetal) `7b8620c` | 先用上游项目 [0016 至 0028 补丁](../patches/native-metal/)，再应用 [格式转换](../patches/opd2511-16g/metal-scanout.patch)与[缓存补丁](../patches/opd2511-16g/metal-cached.patch) |
| [Ath12kWifi](https://github.com/UniXNU/Ath12kWifi) `61c3fac`、wpa_supplicant 2.12 | 无线驱动和 macOS 客户端构建 |

源码版本与构建输入检查见 [rebuild.py](../tools/opd2511_16g/rebuild.py)、[storage_read.py](../tools/opd2511_16g/storage_read.py) 和 [board_wifi.py](../tools/opd2511_16g/board_wifi.py)。原厂固件、系统卷、运行组件和设备备份需自行合法取得，本仓库没有包含这些内容。
