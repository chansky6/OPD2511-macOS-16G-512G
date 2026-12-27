# OPD2511 Phase 7 里程碑进度存档（M1 – M17b）

更新日期：2026-12-28
设备：OPPO Pad 5 Pro（`OPD2511`，SM8850P / Adreno 840 / 12 GB + 256 GB）
系统：macOS 27.3（`26C5035r`，`arm64e`，XNU 12377 / UniXNU，双系统 `boot_a` `tries=1`）

---

## 1. 当前运行基线（M17b）

- **内核页模型**：`ICELAND_VM16K=1`（4 KiB 硬件页粒度上的 16 KiB 逻辑 VM 页，`pagesize = 16384`，`hw.pagesize = 16384`）
- **CPU / 功耗**：8 核 `ArmCpu` + `ArmCpu PR #17` PSCI 单核 C4 省电（`psci-idle=1` 默认启用，省电/均衡档进入 C4，性能/极致档保持 WFI）+ OSI 深度休眠级联
  - 拔电亮屏静置（均衡档 `PerfMode=1`、120 Hz、Wi-Fi 在线）实测：**3.70–4.33 W**（优化前约 7.5 W，降幅 ~42–50%）
  - `PsciIdleTotal` 持续稳定增长（~1,170–1,520 次/秒），**`PsciIdleFails = 0`**
- **图形与显示**：Adreno 840 Metal + DPU 13.0 4 层 UBWC 直出 + 60 / 90 / 120 / 144 Hz DFPS 动态刷屏
- **视频硬解**：Iris VPU 4.0（H.264 / HEVC 硬解，实测会话 `drop = 0`）
- **无线与外设**：WCN7860 Wi-Fi 7（0 错包）、蓝牙 H4（0 错）、NT36536 触控（`18 ms / 20u` 低延迟）、扬声器 48 kHz、USB-C、双 SC8547D 67 W SuperVOOC 2.0 快充、`battery=2` 原生 `AppleSmartBattery` 遥测
- **原生前摄**：`com.opd2511.icelandcamera.ext`（`CMIOExtension` v1.1/3，`[activated enabled]`），识别为 `OPPO Pad Front Camera`
- **磁吸保护壳**：`pogo-w=1` 启用 `BU52053NVX` 霍尔传感器（GPIO98），**合盖息屏 / 开盖自动亮屏**实机验证通过
- **启动体验**：`timeout = 0`、移除 `vc-text=1`，无白字菜单直接进入 macOS 桌面（`args = 1016 B < 1024 B`）
- **配套桌面软件**：`PadMonitor`（圆角面板 build 4）、`PadFpsHud`、`PadAudio`

---

## 2. 关键技术突破与根因修复记录（M10 – M17b）

### M10 – M12：多媒体、无线与基础电源稳定
- **Iris VPU 4.0**：补齐固件加载、时钟与 VideoToolbox 队列管线，实机多段视频硬解 `drop = 0`。
- **Wi-Fi 7 / 蓝牙 / 触控 / 电源**：稳定 WCN7860 收发与 buffer 水位（0 错包、0 firmware crash）、稳定蓝牙 H4、启用 `platform-sleep=1` 与双芯片 SC8547D 67 W SuperVOOC 2.0。

### M13 – M14：原生系统前置摄像头（`CMIOExtension` v1.1）
- 修复 `sysextd` 校验失败（补齐 `NSSystemExtensionUsageDescription`、`com.apple.security.app-sandbox = true`、`com.apple.security.application-groups` 与 `IcelandCameraUserClient` IOKit 例外权限）。
- 修复画质竖纹与高光发紫/热成像反转：内核 `IcelandCameraStream.h` 将 SC820CS 最大模拟增益从 `64x`（`8192`）封顶至 `12x`（`1536`）；扩展端 `ext.m`（v1.1/3）接入实时每帧 `outArgs[4]` stride、高光滚降、过滤饱和/暗区后的 Gray-World 自动白平衡与 3-tap 水平色度平滑。

### M15：全量对齐上游 `UniXNU-iceland@38dd211` 与 `WillNotSleep` 修复
- 完整同步上游 `ed9dc17..38dd211`（DPU 13.0 4 层直出 + 60/90/120/144 Hz DFPS、新版 CPU/GPU DVFS 与 4 档性能模式、Pogo 键盘/触控板与霍尔合盖框架、ARMv8 加密扩展补丁、Edge P 核调度偏置）。
- 修复 `IcelandSleep.cpp` `kIOMessageSystemWillNotSleep` 分支未完整恢复背光/DPU/GPU/触控/调频导致的「息屏瞬间再次按键永久黑屏」问题。
- 设置 `unixnu.toml` `timeout = 0` 跳过白字菜单直进桌面。

### M16 – M16-Final：`ICELAND_VM16K=1`（16 KiB 逻辑页）与触控/UI 打磨
- 连续定位并修复 3 个核心根因，在 4 KiB 硬件页 CPU 上跑通 16 KiB 逻辑 VM 页（解决 Chromium / Microsoft Edge Error Code 5）：
  1. 清理 `patches/xnu-12377/iceland-vm16k.patch` 两处多余右括号语法错误；
  2. 修复 `osfmk/arm/io_map.c` 预虚拟地址步进重叠（`virtual_space_start += alloc_size`），并在 `board.toml` `[kernel.prelink]` 加入 `"--page-size", "16384"`；
  3. 修复 `UniXNU/drivers/Adreno740/NativeAdrenoMemory.h` `NativeAdrenoCpuGeometryMatches()`，允许 16 KiB 逻辑页运行在 4 KiB 硬件 `TCR_EL1`（`TG0=0, TG1=2`）之上，恢复 `WindowServer` 全部 GPU 分配。
- 优化 `IcelandTouchProbe.cpp`：`kTwoFingerHoldoffUs` `40000 → 18000 us`、`kSingleCommitMoveRaw` `40 → 20`（约 2 px），显著降低触屏跟手延迟。
- 开启 `battery=2` 激活 `AppleSmartBattery` 完整遥测；新增 `PadMonitor` / `PadFpsHud` / `PadAudio` 纯源码与 `macos-26` CI 构建，并在 build 4 修复 `NSVisualEffectView`（`BehindWindow`）底部直角溢出（9-slice `maskImage` 圆角遮罩 + `invalidateShadow`）。

### M17 – M17b：PSCI C4 省电与磁吸保护壳合盖休眠
- 合入 `UniXNU/ArmCpu PR #17`：在 `ArmCpu::idleNotify` 启用默认 `psci-idle=1` 单核 C4 休眠（保留外接屏保护、`gPsciIdleHold` USB Host 锁、16 次失败熔断、性能/极致档切回 WFI），并在 `sleepBootWait()` 合入 OSI 深度休眠 3→2→1→0 级联；移除 `IcelandSleep.cpp` 5 个临时占位强定义，全部 PSCI 符号由 `ArmCpu.o` 强导出。
- 实测拔电亮屏待机功耗从 ~7.5 W 降至 **3.70–4.33 W**（`PsciIdleFails = 0`）。
- 实证 OPD2511 霍尔传感器为同款 `BU52053NVX`（`kaanapali_bu52053nvx_0.json`），在 `unixnu.a840-m17b.toml` 追加 `pogo-w=1`（`args = 1016 B < 1024 B`），实机验证磁吸保护壳合盖息屏 / 开盖自动亮屏一次通过。

---

## 3. 待收尾项与下一阶段规划（Phase 8）

### 近期收尾
- [ ] 部署 `ShengAudioPlugIn_eq` 至 `/Library/Audio/Plug-Ins/HAL/ShengAudio.driver` 使 `PadAudio` 10 段 EQ 实际生效。
- [ ] 实机核验原生麦克风录音（驱动已加载 `mic rdy=1`）、USB-C DP 外接屏与 Pogo 官方键盘。
- [ ] 合并 `ArmCpu #16`（中断风暴防护）补丁。

### Phase 8 重点特性（M18 – M20）
1. **M18 — DPU 13.0 硬件 AVR 静止自动降 30 Hz**：利用原厂 FDT 已验证的 `30 Hz` porch（`vfp=0x1fbe`，精确 120 Hz 四倍）与硬件 `INTF_AVR_*` / `DSI_VID_CFG0_AVR`，遵循「仅在下一帧 VSync 中断退出 AVR」防 NT36536 TDDI 复位原则，并排查软件 VSync 定时器与 GPU 539 MHz 空载底噪，目标将亮屏待机进一步压向 ~2 W。
2. **M19 — 自动弹出屏幕虚拟键盘（`PadOsk`）**：纯 macOS 用户态 `InputMethodKit` 面板 + `IOHIDUserDevice` + 零轮询 LaunchAgent，无实体键盘时点输入框自动弹起，兼容中文拼音输入法与横竖屏。
3. **M20 — 原生传感器（自动亮度 / 原彩 / 四向自动旋转 / 触控跟随）**：基于现有 `IcelandAdspProbe` GLINK 底座按 4 级安全梯子接入高通 Sensor Core（QMI Service 400 + FastRPC），发布原生 `IOHIDEventService` 并联动屏幕旋转与触控坐标映射。
4. **高地址物理内存释放（UEFI 侧）**：扩展高段物理内存映射，将 12 GB 机身在 macOS 下的可用内存从 `8.75 GiB` 提升至约 `10.5+ GiB`。
