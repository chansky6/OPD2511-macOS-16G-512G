# Mac27-for-OPPOpad5pro

OPPO Pad 5 Pro（`OPD2511` / `OP6546L1`，12 GB RAM + 256 GB UFS 4.1，Qualcomm **SM8850P / Snapdragon 8 Elite Gen 5 / Adreno 840**）原生运行 **macOS 27.3（`26C5035r`，`arm64e` / UniXNU）** 的纯源码进度、配套工具与文档仓库。

> **严格零二进制规范**：本仓库仅保存纯文本进度文档、源码补丁、配套 App 源码、GitHub Actions 构建流与刷写脚本。任何闭源固件、原厂分区备份、IPSW/DMG 镜像、`.icns` 资源或编译产物均不提交入库。

---

## 硬件与功能支持现状（截至 M17b · 2026-12-28）

| 模块 | 状态 | 实机验证状态与关键指标 |
| --- | :---: | --- |
| **系统与内存模型** | ✅ | macOS 27.3（`26C5035r`，`arm64e`）无白字直进桌面；**`ICELAND_VM16K=1`（`pagesize = 16384`）**，Chromium / Microsoft Edge 正常运行，`swap = 0`；当前可用内存 `8.75 GiB`（12 GB 机身） |
| **CPU 与省电调度** | ✅ | 8 核 `ArmCpu` 全启用 + 4 档调度（省电/均衡/性能/极致）与解温墙；已合入 **`ArmCpu PR #17` PSCI 单核 C4 省电**，拔电亮屏静置（均衡档、120 Hz）整机功耗由 ~7.5 W 降至 **3.70–4.33 W**（`PsciIdleFails = 0`） |
| **GPU / 显示 / 刷屏** | ✅ | **Adreno 840 Metal** 硬件加速 + **DPU 13.0 四层直出（UBWC）**；3392×2400 支持 **60 / 90 / 120 / 144 Hz** 硬件动态刷新率（DFPS）实时切换 |
| **视频硬解** | ✅ | **Iris VPU 4.0**（H.264 / HEVC 硬解，实测 `drop = 0`） |
| **无线网络与蓝牙** | ✅ | **Wi-Fi 7（WCN7860 / `ath12k`）** 收发 0 错包 + **蓝牙 H4** 激活无错 |
| **触控与音频** | ✅ | Novatek `NT36536` 多点触控（已优化双指/跟手延迟 `18 ms / 20u`）；扬声器 48 kHz 正常输出；原生麦克风驱动就绪（待实录验证） |
| **电池与快充** | ✅ | `battery=2` 发布原生 `AppleSmartBattery` 遥测；**双芯片 SC8547D 67 W SuperVOOC 2.0** 默认启用（`6.1 A` 硬件护栏） |
| **前置摄像头** | ✅ | 原生系统摄像头扩展 **`IcelandCameraExtension`（`CMIOExtension` v1.1）**，系统与 QQ / Photo Booth 识别为 `OPPO Pad Front Camera`；已修复 12x 增益抗竖纹、高光滚降抗发紫与动态 stride |
| **休眠 / 唤醒 / 磁吸壳** | ✅ | `platform-sleep=1` + OSI 深度休眠级联 + 修复 `WillNotSleep` 连续按电源键不黑屏；已开启 **`pogo-w=1`（`BU52053NVX` GPIO98 霍尔传感器）**，**磁吸保护壳合盖息屏 / 开盖亮屏**实机通过 |
| **配套桌面工具** | ✅ | 纯源码 + `macos-26` CI 自动构建：**`PadMonitor`**（圆角面板 build 4，实时瓦数/频温/PSCI/刷屏/性能档/切安卓）、**`PadFpsHud`**、**`PadAudio`**（10 段 EQ 面板与 `ShengAudioPlugIn_eq`） |
| **USB-C / 外接屏 / Pogo 键盘** | 🟡 | USB-C 宿主/角色切换正常；USB-C DP 输出（`icedp_out`）与 Pogo 键盘驱动已在内核，待实机外设覆盖 |

---

## 硬件基线（`OPD2511` 12+256）

与 OnePlus Pad 3 Pro（`OPD2513` / [`UniXNU-iceland`](https://github.com/UniXNU/UniXNU-iceland)）主控与外设同源（SM8850P、3392×2400 `XN251_P_D_A0024_vid`、双 `KTZ8869`、`NT36536` 触控、Adreno 840、6× 功放、`WCN7860`、`SC8547D`、`BU52053NVX` 霍尔传感器），仅 3 处板级差异：

1. **12 GB RAM**：高段干净内存止于 `0xAFFDBEFFF`（当前 `memory@8c0000000` 映射 8 GiB，macOS 可见 `8.75 GiB`）。
2. **256 GB UFS 4.1**：`sda` 总计 `61,853,696` LBA（4096 B/扇区）；`sda11`（`rawdump`）LBA `49,736..115,271`；`sda16`（`unixnu`）承载双系统 macOS APFS 卷。
3. **双槽防变砖布局**：`_b` 槽保留完整 Android（永不触碰）；`_a` 槽专用于 macOS，每次通过 `tools/flash_boot_a_tries1.ps1` 以 `tries=1` 刷写，异常重启自动回退安卓。

---

## 里程碑进度

- [x] **Phase 1–5**：真机硬件基线、Mu-Silicium UEFI + `BootShim` + 8 KiB 重定位 AVB 尾、Linux `arm64e` XNU 交叉编译、Stage-3 零 Panic 首启。
- [x] **Phase 6**：完整外设版 `iceland_macos_defconfig` 编译与真机首测零 Panic 通过。
- [x] **Phase 7（M1–M12）**：双系统分区落地进入 macOS 27.3 桌面；打通 Adreno 840 Metal、DPU 13.0 直出、Iris VPU 4.0 硬解、Wi-Fi 7（WCN7860）、蓝牙 H4、NT36536 触控、音频、USB-C、双 SC8547D 67 W SuperVOOC 2.0。
- [x] **Phase 7（M13–M14）**：新增原生系统前置摄像头 `CMIOExtension`（`tools/iceland_camera_cmio/`），SC820CS 12x 增益封顶 + 高光滚降 + 动态 stride 解决竖纹与发紫。
- [x] **Phase 7（M15）**：全量对齐上游 `UniXNU/UniXNU-iceland@38dd211`（DPU 13.0 4 层直出 + 60/90/120/144 Hz DFPS、新版 CPU/GPU DVFS 与 4 档调度、Pogo/Hall 驱动），修复 `IcelandSleep` `WillNotSleep` 瞬时打断休眠黑屏，设置 `timeout = 0` 跳过白字菜单。
- [x] **Phase 7（M16–M16-Final）**：攻克 3 处阻塞打通 **`ICELAND_VM16K=1`（`pagesize = 16384`）**，彻底解决 Edge / Chromium 崩溃；触控延迟优化至 `18 ms / 20u`；开启 `battery=2` 完整遥测；新增 `PadMonitor`（圆角面板 build 4）/ `PadFpsHud` / `PadAudio` 源码与 CI 构建流。
- [x] **Phase 7（M17–M17b）**：合入 `UniXNU/ArmCpu PR #17` PSCI 单核 C4 省电与 OSI 深度休眠级联，亮屏静置功耗降至 **3.70–4.33 W**；追加 `pogo-w=1` 启用 GPIO98 霍尔传感器，**磁吸保护壳合盖息屏/开盖亮屏**一次通过。
- [ ] **Phase 8 规划（M18–M20，参考 [`yzddmr6/onepluspad-2pro-macos`](https://github.com/yzddmr6/onepluspad-2pro-macos)）**：
  - **M18**：DPU 13.0 硬件 AVR 静止自动降 **30 Hz**（原厂 FDT `vfp=0x1fbe`）+ 空载功耗下探 **~2 W**；
  - **M19**：纯用户态自动弹出屏幕虚拟键盘（`PadOsk`）；
  - **M20**：高通 Sensor Core（ALS 自动亮度 / 原彩 + 加速度计四向自动旋转 + 触控旋转跟随）及高地址内存扩容（`8.75 GiB → ~10.5+ GiB`）。

详细 Phase 7 技术总结见 [`docs/PHASE7_PROGRESS_M17B.md`](docs/PHASE7_PROGRESS_M17B.md)。

---

## 目录结构

| 路径 | 说明 |
| --- | --- |
| `UniXNU-sm8850-common/` | 自建 SM8850P Format 2 SoC 源码仓库（`soc.toml`、`sm8850.config`、`sm8850.dtsi`、`patches/xnu-12377/`） |
| `patches/` | `OPD2511` 12+256 适配补丁、Adreno 840 / NativeMetal 补丁与 Linux `arm64e` 构建兼容补丁 |
| `uefi-patches/` | 实机验证通过的纯源码 UEFI 补丁与上游基线 commit |
| `tools/iceland_camera_cmio/` | 原生系统前置摄像头 `CMIOExtension` 源码与构建脚本（`v1.1`） |
| `tools/pad_tools/` | 配套桌面工具源码：`PadMonitor`（build 4）、`PadFpsHud`、`PadAudio` 与 `ShengAudioPlugIn_eq` |
| `tools/flash_boot_a_tries1.ps1` | `_b` 活动槽布局下已验证的 `IBootControl` + `tries=1` 安全刷写脚本 |
| `.github/workflows/` | `macos-26` 云端自动编译 workflow（`IcelandCamera`、`PadTools`） |
| `docs/` | 各阶段移植报告与里程碑文档（含 [`docs/PHASE7_PROGRESS_M17B.md`](docs/PHASE7_PROGRESS_M17B.md)） |
| `handoff/` | 审核报告、DTS 取证表与产物 SHA-256 清单 |

---

## 致谢与上游参考

- [UniXNU/UniXNU](https://github.com/UniXNU/UniXNU) · [UniXNU/DarwinBoot](https://github.com/UniXNU/DarwinBoot) · [UniXNU/NativeMetal](https://github.com/UniXNU/NativeMetal) · [UniXNU/ArmCpu](https://github.com/UniXNU/ArmCpu)
- [UniXNU/UniXNU-iceland](https://github.com/UniXNU/UniXNU-iceland)（OnePlus Pad 3 Pro / SM8850P 移植参考）
- [yzddmr6/onepluspad-2pro-macos](https://github.com/yzddmr6/onepluspad-2pro-macos)（OSK、DPU AVR 30 Hz、传感器与生态架构参考）
- [Project-Silicium/Mu-Silicium](https://github.com/Project-Silicium/Mu-Silicium)
