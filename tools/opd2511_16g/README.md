# OPD2511 16 GB + 512 GB 实机适配

适用于 OPPO Pad 5 Pro 国行 `OP6546L1`（SM8850P），ColorOS `OPD2511_16.0.10.500(CN01)`。**2026-12-30，八核配置下，macOS 27.3（26C5035r）的纯 GPU 传帧、触控、菜单栏和 Dock 已获实机确认。** 设备所有者可流畅点开和关闭苹果菜单。此前的八核对照包显示过 `CPU 8`。长期运行、键鼠和持续帧率尚未验证。平板默认启动 ColorOS A 槽，未安装永久双启动菜单。

[项目首页](../../README.md) · [最近配置对照与上游来源](../../docs/OPD2511-16G-PROGRESS.md)

本页记录已经写入独立系统卷的这台平板。新克隆仓库可在根目录运行 `python3 -B tools/opd2511_16g/check_source.py`。其余镜像、内核及启动命令需要对应的本地输入和回执。

## 再次进入已安装的 macOS

建议先用已实测的 `gpu-meter`。它启用 Adreno 840 Metal、纯 GPU 传帧、四个源缓冲区缓存和 NT36536 触控。右上角显示帧号和处理时间。若不需要这两组数字，将下列两个命令中的 `gpu-meter` 同时换成 `gpu-cache`。无数字版已通过镜像对比和离线校验，尚未单独在平板上启动。

1. 保留这台 Mac 上的项目目录和 `out/`。在项目根目录运行 `python3 -B tools/opd2511_16g/launch.py --verify-adreno --performance gpu-meter`，检查本机启动镜像和 33 段系统卷写入回执。这一步不访问平板。
2. 只连接这台平板，手动进入 **Bootloader Fastboot**。本机从 ColorOS 发出 `adb reboot bootloader` 后曾直接回到 Android。
3. 在项目根目录运行下面的命令一次。启动器核对槽位、分区大小和镜像后发送 `fastboot boot`。不要在同一个 Fastboot 会话重复发送。

```sh
python3 -B tools/opd2511_16g/launch.py --boot-adreno --performance gpu-meter
```

苹果进度条约四成时可能消失，随后会有数分钟的黑色背景。可以等到通知、菜单栏和 Dock 依次出现。**约 15 分钟的自动重启计时从内核启动阶段开始，包含等待桌面的时间。** Data 卷的修改仅保留在内存里，避免登录个人账号或存放重要文件。重启后仍可使用同一系统卷，无需再刷入。

两个临时镜像都位于 `out/opd2511-storage-read/system-gpu-paced/<配置名>/device/temporary.img`。启动器会核对 SHA-256。若检查失败，先核对本机文件和设备身份。请勿把临时镜像写入任一启动槽。

| 配置名 | SHA-256 |
| --- | --- |
| `gpu-meter` | `2278a8043fab6e63de43c3f62ce796a192a9968d3a740591961de9fb855cdeee` |
| `gpu-cache` | `9f232247e1f0596d87e7a75a89e855227ed1ea7a843c2a1376e7b54fb38a811d` |

## 当前存储与备份

ColorOS 在 A 槽，Fastboot 报告 A 成功、B 不可启动。保留两槽及其启动镜像。原仓库的 `tools/flash_boot_a_tries1.ps1` 假定 Android 位于 B 槽，会覆盖本机正在用的 A 槽，请勿运行。不要切槽、重新拆分、恢复出厂设置或回写原 GPT。

这台设备的 `sda` 共 124444672 个逻辑块，每块 4096 字节。下表中的 LBA 包含首尾，仅记录本机实测值。

| 时间 | 分区 | 起始 LBA | 末尾 LBA | 用途 |
| --- | --- | ---: | ---: | --- |
| 原始备份 | `sda15` | 4444908 | 124444666 | 原始 `userdata`，占满尾部空间 |
| 调整后 | `sda15` | 4444908 | 99278591 | ColorOS 重建的数据区 |
| 调整后 | `sda16` | 99278592 | 124444415 | `unixnu`，96 GiB |

经设备所有者授权，调整了 `sda` 主备 GPT 中的四个块，逐字节核对了包含保护 MBR 的 11 个块，随后通过原厂恢复模式重建了数据区。原应用、个人文件和设置已清除。重建后确认 ColorOS 可以启动。记录见 `out/opd2511-install/evidence/physical-gpt.json`。旧分区表与新文件系统不同，恢复原 GPT 不能恢复原数据。

备份目录见 `inputs/OPD2511-preflight.json` 的 `backup.directory`。其中的 `verify.py` 已复核 232 项 SHA-256、107 份系统与固件镜像、6 组主备 GPT 及 A/B super 元数据。未包含 `userdata`、`metadata` 和个人资料。只在虚拟磁盘上演练过 GPT 回滚，未做整机还原。保留备份及清单，勿运行旧的分区调整和还原镜像。

## 系统卷和启动保护

- `out/opd2511-install/shngroot/root.img` 为 17466130432 字节。Mac 端核对了 OS、SystemOS、App 三个镜像的 SHA-384、SHA-256 和 APFS UUID，整包 SHA-256 为 `221d18c76ccd6bcc0ec9141508ef109a254783d029b04e3401993450440ccc7a`。
- Fastboot 35.0.2 向 `unixnu` 写入 33 段，发送和写入均返回成功。未执行整分区设备端回读。刷写记录位于 `out/opd2511-install/physical/tool35/`。已安装设备正常试启动不需要再传系统卷。
- 在 `out/opd2511-storage-read/` 下，软件显示包位于 `system-display/candidate/`，修复驱动后的 Adreno 包位于 `system-gpu-abi/`，带 60 Hz 软件刷新和空闲诊断的包位于 `system-idle-panel/`。EFI 重新校验高位内存和 `0xc5000000` 的 128 KiB DMA 区。XNU 校验两份 GPT 和完整的 4096 字节 SHNGROOT 头，只允许读取指定系统范围。UFS 写入、同步和持久日志关闭。
- 临时 Data 卷以 64 GiB 的稀疏种子为基础，新增内容按需保存在 XNU 可用的 6 GiB 内存中。旧包修改页和索引合计上限 1 GiB，`io-data`、`io-reclaim`、`io-desktop` 和 `io-reason` 为 2 GiB。分配失败会向上层返回错误，重启后修改丢失。单核与八核版本都使用 4 KiB 页。诊断包分别定时 180 秒和 420 秒，桌面测试包定时 900 秒。异常时仍可能提前重启或停住。

## 桌面启动与临时卷诊断

关闭无线的桌面对照使用 `system-data/io-desktop`，不加载 Wi-Fi 和蓝牙固件，双指不会启动无线。保留八核、触控、纯 GPU 传帧和 900 秒回退。系统卷保持只读。暂不做双指或三指手势，先单指检查菜单栏、Dock 和苹果菜单。静置约 20 秒，拍下右上角的五行读数。如果桌面一直更新，诊断框可能不会出现。

| 位置 | 含义 |
| --- | --- |
| 第二行 `DATA`、`R` | 修改页加索引的占用峰值、累计释放的数据页量，单位 MiB |
| 第二行 `CAP`、`OOM` | 达到 2048 MiB 预算而失败的次数、未到预算但内存分配失败的次数 |
| 第二行 `SW`、`FREE` | 虚拟内存交换已用段和完全空闲的物理页，单位 MiB。空闲量不含可回收的缓存 |
| 第三行 `SWAP` | 图形交换次数，与第二行的虚拟内存交换分开统计 |
| 第四行 `MB`、`E` | 当前常驻的初始页、修改页和索引合计 MiB，以及失败请求总数 |

`io-data` 禁用交换后出现过提前重启，仅保留作离线对照。`io-reclaim` 使用同一内核，恢复默认交换。这两版均出现过提前重启。`io-desktop` 在默认交换配置下移除无线启动参数和运行文件。三版均不扩大 EFI 内存范围。对照见[临时数据卷与桌面启动](../../docs/OPD2511-16G-PROGRESS.md#临时数据卷与桌面启动)。只在后续无线测试时执行[分阶段无线诊断](#分阶段无线诊断)。

如需在开发机复现容量边界，可在仓库根目录运行下列可选测试。它用相同的两版驱动和模拟数据，实际分配到 1 GiB、2 GiB 上限，另需分配器和检测工具的内存。每轮先释放上轮分配的页面。测试不会连接平板。常规源码测试只模拟接近上限的计数，并验证回收、短传输和范围检查。

```sh
OPD2511_RAM_PRESSURE=1 python3 -B tools/opd2511_16g/test_ram_data.py
```

### 重启提示

`system-reason/io-reason` 保留 `io-desktop` 的启动参数和运行组件。确认菜单可操作后，三指同时按住空白处约两秒，记录单行 `DATA CAP OOM FREE SW E`。松手后状态行继续尝试刷新约四秒。各数值与上表同义，`E` 为 Data 失败次数。此版不运行无线工作线程，空闲诊断里的 `WIFI WAIT` 无需触发。

| 读数 | 触发路径 |
| --- | --- |
| `RESET GPU STOP` | 已完成过传帧，图形保护已触发，等待原有重启时限 |
| `RESET XNU PANIC` | 进入内核异常处理或内核异常重启 |
| `RESET SYSTEM REQUEST` | 平台收到系统重启请求 |
| `TIMER DUE` | 900 秒计时进入最后五秒 |

显示行与 USB 枚举分别记录。回连时间包括启动流程和人工操作。若未见文字，不根据回连时刻推断具体重启路径。诊断不会读取桌面像素、持久记录日志或禁用看门狗。

## 实机记录

| 阶段 | 可确认的结果 |
| --- | --- |
| 分区前 | 临时 XNU 到达 BSD。只读测试显示 `GPT PASS`。未找到独立分区时显示 `NO TARGET GPT` 并退出。 |
| 第一次带系统卷启动 | 照片记录 `disk5s1: device is not ready`、APFS `cluster_push() failed with 16`。主机复现大容量种子在无持久后端时拒绝写入，已补充内存写入路径。磁盘编号随枚举顺序变化。 |
| 修复临时写入后 | 屏幕先有滚动文字，随后黑屏并回到 ColorOS。 |
| 增加阶段显示后 | 2026-12-30，USB 从 Fastboot 断开约 104 秒后，以 `OPPO Pad 5 Pro` 重新出现。只看到 MTP，未能读取 Android 启动完成属性，未获得屏幕上的最后一条错误。 |
| 软件显示对照 | 经实机观察到 `launchd` 提示，随后画面变黑。回连后已从 ADB 核对 ColorOS 启动完成。 |
| Adreno 首测与定位 | 初版约 50 秒回连。加入图形状态显示后，照片显示 `GPU 0`、`METAL 0` 和调用 x8 时的 IA 指针认证异常。对应 `trial-20261230-091205`。 |
| 修复 Adreno 的 arm64e 回调 | `trial-20261230-092418` 的第 25 秒照片显示 `GPU 10 METAL 1 OPEN 2 FAULT 0`。用户看到屏幕亮着、背景为黑色。约 206 秒后 Mac 重新识别到平板，ADB 确认 A 槽启动完成。 |
| 原图形包延长至 420 秒 | `trial-20261230-093239` 出现苹果标志和进度条，随后黑色背景持续到自动重启。USB 断开约 447 秒后回连至 ColorOS A 槽。 |
| 60 Hz 软件刷新，420 秒 | `trial-20261230-095323` 在进度约四成后变黑。第 310 和 390 秒照片显示 `SWAP/COPY` 从 26/26 增至 32/32，均为 `REJECT 0 ST 0`。两次均为 `WINDOWSERVER 2 EXIT 1 CODE 0`、`LOGIN 1/0 FINDER 0/0`。随后出现三条后台活动通知，未看到菜单栏或 Dock。USB 断开约 454 秒后回连至 ColorOS A 槽。 |
| 60 Hz 软件刷新，900 秒 | `trial-20261230-100628` 使用上一轮的同一内核。设备所有者确认出现菜单栏和 Dock，并反馈启动慢、桌面加载卡顿。随后通过 ADB 确认 ColorOS A 槽启动完成。USB 监测中途停止，未记录精确回连时间和重启触发方式。 |

这些实机记录保存在本地 `physical/tool35/trial-*/` 目录下。启动前检查和命令日志分别见 `checked.json` 和 `temporary-boot.log`，部分轮次另有 `physical-result.json`。Fastboot 接受启动请求与桌面成功启动需要分别核验。

## 八核、GPU 与触控

| 2026-12-30 实测 | 屏幕与回连 |
| --- | --- |
| `104033`，八核配置加 GPU 传帧 | 看到了背景，未见菜单栏和 Dock。能看到诊断面板时 `GPU COPY 0/0`，未读到 CPU 数字。平板自行提前重启，USB 断开 266.28 秒后回连，ADB 确认 ColorOS A 槽。原因未定，保留该包供排查。 |
| `104717`，八核配置加 CPU 传帧 | 设备所有者读到 `CPU 8`。USB 断开后 237 秒内收到桌面反馈，随后确认菜单栏和 Dock。这是收到反馈的时间上限。该包没有启动触控。USB 断开 926 秒后回连，ADB 确认 ColorOS A 槽启动完成。 |
| `110637`，八核触控版 | 出现桌面背景，未见菜单栏、Dock 或点按响应。第 549 秒重新检测到 Bootloader Fastboot。这一轮未测满定时，未核验 ColorOS 启动。 |
| `112244`，触控诊断版 | 看到了菜单栏和 Dock，触控有效。用户读到 `RAW 1411 SENT 1093 RC 0 FRAME 121`，目测传帧约每 3 秒增加一次。第 587 秒再次检测到 Fastboot。 |
| `114443`，纯 GPU 传帧 | 未进桌面，用户看到重启回 ColorOS。Mac 在约 103 秒时重新识别到 Fastboot，未取得上次重启原因。 |
| `115422`，纯 GPU 加合成调度 | 首帧收到客户端通用错误 `GPU STOP e00002bc`。未读到帧格式。USB 断开 123.81 秒后回连，ADB 确认 ColorOS A 槽启动完成。 |
| `122039`，`gpu-convert` | 首次确认在纯 GPU 传帧配置下看见壁纸。4 分钟后未见菜单栏、Dock 或点击响应。第 429.57 秒重新看到手动进入的 Fastboot。本次未验证定时回退。 |
| `123355`，`gpu-meter` | 触摸时帧号递增，设备所有者确认触摸流畅、菜单栏和 Dock 均出现、苹果菜单打开和关闭流畅。黄色读数曾为 5，表示上一帧的处理用时约 5 毫秒。 |

`--performance smp` 使用 `smp=1 armcpu-spi-ipi=1 armcpu-self-ipi=1`。打包时检查实机 ADT 中的六个能效核、两个性能核、GIC 地址和 PSCI 调用方式。诊断数字来自调度器的可用处理器数。另用 QEMU 的虚拟编号、SGI 和 HVC 启动八颗虚拟 CPU，见本机 `virtual-volume/test-11/serial.log`。该模拟记录了八核定时器与中断计数、launchd 和重启，不能据此推算实机运行速度。

各八核包都开启 Adreno 840 Metal。`smp`、`touch` 和 `touch-debug` 仍由 CPU 把渲染结果传到屏幕。早期实验包 `--performance gpu` 启用 `fb-gpu=1 early-retire=0`，面板中 `GPU COPY` 两项依次是 GPU 传帧完成数和接受数。看到 0/0 时还没有接受过帧，这个计数无法判断 Metal 是否在渲染。单独的 `gop-map-fallback.patch` 修正了 GPU 客户端映射失败后帧队列停滞的问题。在 Mac 上用模拟映射测试了失败、取消和下一帧提交。尚无证据说明这导致了提前重启。补丁编入触控诊断版和纯 GPU 版。在纯 GPU 版中，映射失败会终止传帧。

触控版在八核桌面版上追加 `offline-hid-input=1 touch-hid=1 touch=4`。驱动经 SPI 向 NT36536 的 SRAM 加载固件。实机 FDT 的 258048 字节固件与原厂镜像从偏移 0x50 开始的相应数据一致。ColorOS 输入设备的坐标为 X 0–23999、Y 0–33919。默认横屏 USB-C 朝右。主机测试覆盖触控数据包解析、坐标旋转、双指移动与抬起。实机已验证点按、滑动反馈和菜单交互，其他多指手势待测。

`touch-debug` 额外启用 `opd-input=1`。启动后在右上角读取诊断数字，轻点空白处，再比较计数。画面交接后只在 CPU 传帧完成时绘制两行。画面停止刷新时，数字也会冻结。

- `TOUCH` 的 4、5、6 分别表示正在识别芯片、解析固件、加载固件，8 表示成功读取触控包，9 表示最近一次读取报错。
- `RAW` 统计触控状态更新，`HID` 两项为注册阶段和最近一次事件驱动检测结果。第二项为 1 表示找到了事件驱动。`SENT` 统计上报尝试，`RC` 是最近一次上报返回码，0 表示该次提交成功。未上报时初值为 `ffffffff`。两个触控计数只显示末四位。
- `WIN`、`FINDER`、`DOCK` 表示各进程启动和退出次数，`FRAME` 是显示驱动传输调用累计次数。上述计数不记录输入内容。

### 纯 GPU 测试包

纯 GPU 配置 `gpu-only`、`gpu-paced`、`gpu-convert`、`gpu-meter` 和 `gpu-cache` 均保留八核、触控及 Metal，只有 GPU 客户端报告成功才会结束当前帧。启动阶段保留文字诊断，交接后关闭 CPU 复制、CPU 填黑、缩放、空闲叠字和 DPU 直出。只接受全屏等尺寸的单层画面。当前不支持需要缩放或无图层填黑的显示请求。

GPU 客户端超过约 90 秒未接受待传画面、已接收的帧超过约 30 秒未完成、启动到约 420 秒仍未完成首帧，或出现传帧错误时，会请求提前重启。正常静止的桌面不会触发这项检查。原有 900 秒自动重启仍生效。上述计时依赖内核定时任务正常运行。

`gpu-paced` 增加 `ca-triple-buffer=1 ca-free-wakeup=1`。若首帧失败且没有 GPU 操作在进行，退出前尝试显示 `GPU STOP`。旧客户端只接受 8 位帧，半精度帧、缓冲区导入和 GPU 提交失败都会返回 `e00002bc`。未出现停止页不能排除驱动故障。

`gpu-convert` 沿用 `gpu-paced` 的只读内核和启动参数。NativeMetalV2 客户端用计算着色器传送 BGRA8，按 GOP 颜色表在 GPU 上把线性或已编码的 RGBA16F 转为不透明 BGRA8。CPU 仅准备固定查找表。主机用真实 Metal 和模拟 IOKit 传递接口测试了 3392 × 2400 的三种格式、行尾边界及错误输入。旧客户端在两种半精度输入上都返回了实机同款错误，无法由此推断实机当时的输入格式。

`gpu-meter` 在格式转换基础上缓存最多四个源缓冲区。内核保留六个映射，客户端只复用当前连接中映射编号、地址和导入长度均相同的缓冲区。遇到编号为零的帧会清空缓存。没有复制或保留上一帧的像素快照。

使用 `opgm=1` 时，GPU 在同一次计算任务中绘制右上角的两组数字。绿色四位表示当前帧序号的末四位，黄色三位是上一帧从客户端接收至处理完成的毫秒数，超过 999 显示 999。它不含等待下一次提交的时间。静止时数字也会停住，判断流畅度时需要配合菜单打开或窗口移动。该数字不能直接换算为屏幕刷新率。

`gpu-cache` 使用与 `gpu-meter` 相同的内核、已签名驱动、TrustCache 和 Data 种子。启动参数仅删去 `opgm=1`。两份设备树由打包器各自生成，随机字段及 EFI 文件摘要会不同。

新客户端返回的三位 `GPU STOP` 代码中，首位 1 表示 BGRA8，2 和 3 分别代表线性、已编码的 RGBA16F。末两位是十六进制阶段码。只需记录这个代码。

| 末两位 | 失败位置 |
| --- | --- |
| `01`、`02`、`03`、`04`、`05` | 格式、地址、尺寸、行距、映射长度 |
| `06` | 源缓冲区导入 |
| `07`、`08`、`09`、`0a` | 着色器库、函数、计算管线、颜色表 |
| `0b`、`0c`、`0d` | 命令缓冲区、编码器、GPU 命令执行 |

`e1` 和 `e2` 由内核监测逻辑生成，不适用上表。

## 按键、背光与无线

以下配置都继承八核、纯 GPU 传帧、触控、只读系统卷和 900 秒计时。实机只验证了表内列出的行为。实机回到 Fastboot 不算定时回退成功。当前不启用声音。

| 2026-12-30 | 配置 | 结果 |
| --- | --- | --- |
| 12:54:38 | `io-keys` | 启动时接管背光，无帧号。壁纸停留超过 6 分钟，点击无反应。 |
| 13:04:22 | `io-buttons` | 关闭背光控制，保留帧号。触控、菜单栏和 Dock 正常。音量条出现但格数不变，长按电源键弹出关机菜单。 |
| 13:56:36 | `io-panel` | 启动时启用双 KTZ8869。白字后黑屏，背光亮，未确认桌面。 |
| 14:03:55 | `io-lock` | 与上一轮同一内核，关闭背光控制。开始时画面黑且有帧号，随后进入桌面。电源键短按仅闪一下，苹果菜单锁屏成功。使用者随后手动返回 ColorOS。 |
| 17:14:11 | `io-light` | 只有壁纸，帧号不再增加，触控无反应。约 279 秒后手动回 Fastboot。 |
| 17:19:26 | `io-press` | 同一内核关闭背光。菜单栏正常，短按电源键可停留在锁屏页。约 300 秒后手动回 Fastboot。 |
| 17:24:46 | `io-radio` | EFI 内存检查阶段出现绿、绿、红，仍在 Fastboot，未启动无线。 |
| 18:31:47 | `io-ready` | 还没触发背光初始化就停在壁纸，触控与帧号无变化。 |
| 18:42:25 | `io-wake` | 关闭额外的桌面刷新唤醒逻辑，停在第 44 帧。读到了三段 EFI 常规内存。 |
| 19:07:06 | `io-trace` | Fastboot 接受启动。约 956 秒后回到 ColorOS A 槽，已核对分区链接。桌面、背光及重启方式待确认。 |
| 20:04:22 | `io-guard` | 进入 macOS，苹果菜单可正常开关。三指手势可调暗和调亮。「显示器」滑块能移动，屏幕亮度不变。使用者手动回到 Fastboot。 |
| 20:14:03 | `io-pools` | 绿、绿、红。EFI 第三阶段退出，未运行无线驱动。 |
| 20:21:23 | `io-fit` | 进入 macOS，Wi-Fi 按钮灰色。黑屏并自行重启，随后按键进入 Fastboot。A 槽仍正常。 |
| 20:38:10 | `io-stage` | 壁纸可刷新，第 435 秒 GPU 完成 809 帧，第 555 秒仍在等 Dock。三指状态遮住了第三行。约 747 秒后回到 Fastboot，A 槽正常。 |
| 20:57:36 | `io-session` | 苹果菜单可用。由 `READY` 转为 `WIFI ERR START F0 E-19 C0 M0 S0 B0`。定时重启后使用者按键进入 Fastboot。 |
| 21:23:24 | `io-peach` | 只有壁纸和局部交互。Data 报错累计至 506629。约 942 秒后自行进入 Fastboot。经普通重启，ADB 已确认 ColorOS A 槽启动完成。 |
| 21:56:46 | `io-data` | 出现菜单栏、Dock。设备随后自行重启，使用者按键回到 Fastboot，USB 断开约 257 秒。A 槽与分区大小未变。 |
| 22:07:56 | `io-reclaim` | 苹果菜单可打开，菜单栏和 Dock 可见。无线显示 `READY`。双指长按之后仍能操作一段时间，随后自行重启。USB 约 322 秒后回连，ADB 确认 ColorOS A 槽启动完成。 |
| 22:22:14 | `io-desktop` | 桌面正常，空闲面板短暂可见，没读到数值。突然自行重启后使用者按键进入 Fastboot。USB 在约 359 秒后回连，A 槽和分区大小未变。 |

- [OpdPowerKey.h](OpdPowerKey.h) 区分短按、长按和读数失败。早期 `io-lock` 在 HID 回调中连续提交 Control + Command + Q 的按下与释放报告，实机只闪了一下。修订后的 [OpdLock.inc](OpdLock.inc) 已在 `io-press` 上确认有效。
- `io-late` 在 WindowServer 和 Dock 连续运行至少 3 秒、且期间至少新增两次 GPU 传帧完成后才探测背光。双芯片初始读数必须相同且在 1–2047 内。注册时保留当前亮度，忽略零值请求，非零请求限制在 96–2047。I²C 出错后停止写入。逻辑见 [OpdPanel.h](OpdPanel.h)。
- `io-wifi` 隔离验证无线，`io-live` 合并无线和延迟背光。无线配置为 PCIe 设备预留 `0xb0000000` 起的 128 MiB，校验六个本机固件文件和独立签名的 wpa_supplicant 2.12。配置仅含 `ap_scan=1`，没有预设网络。这些配置保留用于离线对照。

### 外设修订版

复现锁屏请用 `io-press`。本机启动包位于 `out/opd2511-storage-read/system-controls/io-press/device/temporary.img`。先以 `--verify-adreno --performance io-press` 核验，再按上文的单次启动步骤将 `gpu-meter` 换为 `io-press`。短按电源键后立即松开，触控可能无法在锁屏页输入密码。长按关机菜单和锁屏均不能证明睡眠唤醒可用。

`io-radio` 及 `io-combo`、`io-wifi`、`io-live` 共用的无线 DMA 区未通过实机检查。保留旧镜像作离线对照，启动器已禁止发送。请勿直接使用 Fastboot 绕过检查。实测详情见[本机 EFI 内存检查](../../docs/OPD2511-16G-PROGRESS.md#本机-efi-内存检查)。

### 手势背光与无线内存检测

`io-ready` 与 `io-wake` 位于 `system-interactive`，已实测两者都曾停在壁纸。新的 `io-trace` 位于 `system-trace`，包含队列重试修复。保留分步锁屏、八核、纯 GPU 传帧、临时 Data 和 900 秒计时。该配置关闭声音、无线及平台睡眠。背光操作可能导致画面停滞。以下步骤针对这台已有系统卷和本地镜像的验证机。

1. 在 Mac 运行 `python3 -B tools/opd2511_16g/check_board_image.py io-guard`。通过后，按上文步骤在新进入的 Bootloader Fastboot 中临时启动一次，配置名用 `io-guard`。
2. 记下右上角 `GRAPHICS` 的 `RAM` 一行。四组数字只用于下一版无线驱动选址，和当前可用内存总量无关。启动时不申请这些候选区。
3. 菜单栏和 Dock 出现后，单指验证苹果菜单可以打开、关闭。随后在桌面空白处双指按住 3 秒，松开后再单指滑动。此时才允许注册背光类和接触 I²C。若画面卡住，停止操作。
4. 等 5 秒。横屏、USB-C 朝右，在屏幕下三分之一的空白处用三指同时按住约 2 秒后松手。变暗后，在上三分之一做同样的动作调亮。单次步长为 128，范围 96–2047，不自动重复。
5. 系统滑块单独验证。控制中心无可用亮度滑块，「系统设置 → 显示器」中的滑块能移动，实测未改变屏幕亮度。锁屏放在最后。

`io-guard` 位于 `system-cancel`。它与 `io-trace` 保留相同的手势和启动参数，另修正了主屏取消请求后仍计时的问题。三指调光已经在 `io-guard` 上实测，两版需分别进入新的 Fastboot 会话。

`io-trace`、`io-guard` 和分段无线包在 GPU 至少完成一帧、连续 15 秒没有新帧、没有未完成的 GPU 传帧且无错误时显示五行计数。静止桌面也可能出现计数。再次刷新时，GPU 会覆盖文字。若壁纸停滞，单指滑动 5 秒，记录前后两组读数。

- `ALIVE` 是内核心跳秒数。`WIN`、`DOCK`、`FINDER` 依次显示进程启动和退出次数。
- `RAW` 是触控采样次数，`HID` 是送交 HID 的次数。`WAIT` 是 GPU 客户端等待次数。`TIMEOUT` 表示系统取消交换的次数。
- `SWAP`、`GPU`、`RET` 分别是接受、完成 GPU 传帧、结束交换的计数。`PENDING` 表示等待提交。`REJECT` 和 `WHY` 是拒绝次数和最近原因。
- `PANEL` 为 1 时仍在等手势，2–4 为启动和准备阶段，5 为双芯片初次读数通过，6 为服务已注册，9 为总线或回读错误。`LEVEL` 是已确认亮度。无线专用版不启用背光，显示 0。
- `io-fit` 最后一行为 `WIFI` 阶段（十六进制）、`PAGES` 峰值页数、`MISS` 分配失败次数、`SCAN` 扫描次数和 `BSS` 网络数量，不显示网络名或密码。首次试验只检查网络列表。

`io-pools` 未通过实机第三阶段检查。`io-fit` 使用相同的内核、运行组件和三段地址，以 LZMA 压缩，进入了 macOS，随后意外重启。启动器仅允许离线核验这两个版本。精简版和分阶段版若在第三阶段显示红色，最下方六块的第一块代表阶段，红为初次检查，黄为申请，白为复查，蓝为未取得有效内存表。后五块依次对应内核、UFS、70 MiB、20 MiB、6 MiB 无线区。绿色表示通过，红色表示失败，灰色表示未检查。看到红块后，先重启再进入新的 Fastboot 会话。

### 分阶段无线诊断

`io-reclaim` 延续 `io-peach` 的无线配置。无线包目前只允许 `io-reclaim` 上机，`io-peach` 与 `io-data` 保留用于离线对照。`io-stage` 与 `io-session` 保留用于离线对照，均缺少本机 PCI 设备项。这些版本均保留 `io-guard` 的主屏取消保护。无线内存在 EFI 阶段预留，驱动等到手势通过检查后才操作无线芯片。无线试验关闭背光控制和声音。**三指查看状态，双指才启动无线**，与背光版手势的用途不同。

1. 在 Mac 上运行 `python3 -B tools/opd2511_16g/check_board_image.py io-reclaim`，按前述步骤单次临时启动。先只用单指。如果停在壁纸，静置约 20 秒，记录五行读数。如果出现菜单栏和 Dock，单指开关苹果菜单。
2. 空白处用三指按住约 2 秒，松开，记录 `WIFI` 一行。`READY` 表示桌面进程和控制器已就绪，仍在等手势。`ERR` 后的词标记发生错误的阶段。只做对照时，保持单指操作，跳过下一步。
3. 确认苹果菜单能开关且状态为 `READY` 后，先松开所有手指至少 1 秒，双指按住空白处 3 秒，松开后单指滑动，再松开。启动需要新的触控报告和 GPU 帧。工作线程等候约 12 分钟后停止，若此时显示 `ERR DESK` 或 `ERR READY`，说明等待结束，无线芯片没有上电。请勿登录或输入网络密码。
4. 再次三指按住约 2 秒，观察 `WIFI` 一行。状态行仅在 GPU 已完成传帧且没有新任务占用屏幕时绘制。观察控制中心的开关和网络列表，勿记录网络名称。

| 读数 | 含义 |
| --- | --- |
| `FILES`、`NET`、`DESK`、`READY` | 运行组件、网络控制器、桌面进程、等待手势 |
| `MAP`、`POWER`、`PCIE`、`SMMU`、`DMA` | 寄存器映射、上电、链路、地址映射、缓冲区初始化 |
| `CTL`、`MSI`、`START`、`BOOT`、`EN0`、`UP` | 控制服务、中断、启动驱动、等待固件、调用接口挂接、挂接函数已返回 |
| `F`、`E`、`C`、`M`、`S`、`B` | 驱动阶段、最近错误、控制会话、分配失败次数、扫描计数、网络数量 |

`UP` 单独不能证明系统开关可用或能联网。固件阶段和扫描统计按约 5 秒的周期刷新。若平板异常发热或停止响应，请停止操作并按下文恢复。

`io-session`、`io-peach`、`io-data` 和 `io-reclaim` 的第三行把 `PENDING`、`REJECT`、`WHY` 简写为 `P`、`R`、`W`。第四行 `LOGIN`、`SET`、`UI`、`CC` 分别统计 loginwindow、Setup Assistant、SystemUIServer、ControlCenter 的启动和退出次数。`MB` 为内存盘常驻量，单位 MiB，包含初始内容。`E` 为内存盘请求失败次数。第五行的 `E` 仍指无线错误。三指手势只刷新第五行。

`io-peach`、`io-data` 和 `io-reclaim` 最后一行增加十六进制 `D`。从低位到高位依次表示已读取 AMSS、区域数据库、板级数据、M3、辅助微码、QDSS 配置。`D3f` 表示六份文件都曾被取到，不代表芯片已接受配置。只有 `S` 增加才表示驱动报告扫描完成，`B` 为当前网络数。单独核对系统开关和列表。不要发送或记录网络名及密码。

构建需要 `../pad5mac/work/checkouts/UniXNU-sheng/drivers/Ath12kWifi/out/ath12k-src`、`ath12k-wifi-macos27` 缓存及原始符号映射。版本和补丁来源见[设备匹配](../../docs/OPD2511-16G-PROGRESS.md#wcn7860-设备匹配)。

构建使用新目录，已有输出时只做核验。按顺序分别使用 `system_ro.py build` 和 `verify` 配合下表开关，再用对应打包命令。启动器另行核对固定镜像摘要。

| 内核开关 | 打包子命令 | 用途 |
| --- | --- | --- |
| `--interactive` | `pack-io-ready`、`pack-io-wake` | 历史对照 |
| `--trace-queue` | `pack-io-trace` | 传帧重试、队列计数和手势背光 |
| `--cancel-guard` | `pack-io-guard` | 取消主屏排队请求后清除等待标记 |
| `--pools` | `pack-io-fit`、`pack-io-pools` | 分段无线内存，两版仅供离线对照 |
| `--staged-radio` | `pack-io-stage` | 分段无线内存、手势后启动无线、三指状态行，旧版仅离线 |
| `--session-status` | `pack-io-session` | 增加登录和临时数据卷计数，修正三指状态行覆盖，旧版仅离线 |
| `--peach` | `pack-io-peach` | WCN7860、手势启动和 QDSS 状态，旧版仅离线 |
| `--ram-data` | `pack-io-data` | 临时卷回收、2 GiB 修改上限，关闭交换，仅离线 |
| 同一 `--ram-data` 内核 | `pack-io-reclaim` | 保留回收与上限，恢复默认交换配置 |
| 同一 `--ram-data` 内核 | `pack-io-desktop` | 默认交换，移除无线启动参数和运行文件 |
| `--reset-notice` | `pack-io-reason` | 纯桌面包，增加三指内存读数和重启提示 |

驱动逻辑见 [OpdInteractive.h](OpdInteractive.h)、[交互背光补丁](../../patches/opd2511-16g/interactive-panel.patch) 和 [EFI 内存统计](radio_survey.h)。

## 图形诊断与修复

实机照片的第一个参数指向 `NativeAdrenoGmuContextBringup` 的寄存器映射，第二个参数为 `0x28`，与读取 ID2 一致。旧 Adreno 构建脚本从 C++ 编译参数推导 C 参数时移除了 `-mkernel`。两边使用了不同的 arm64e 函数指针约定。参考本机 iceland 源码，`gpu-kernel-c.patch` 改用 XNU 自己的 `startup.o.json` 编译 C 文件。指针认证保留。

`gmu_abi.py` 校验驱动库里的真实 C 对象，再用 QEMU 和内核模式 C++ 调用方在独立模拟内存上检查读取、写入、屏障和越界拒绝。原版停在首次读取，修正版通过，配对日志保存在本机 `out/opd2511-install/evidence/screen/gmu-pair.log`。打包时还会检查内核、模拟器隔离和无目标卷时重启。

早期单核图形包按 `smp=0` 只公布引导 CPU，保留 PSCI 重启接口。右上角 `GRAPHICS` 使用显示驱动持有的 GOP 映射，准备传帧时停止更新。`GPU 10` 代表驱动自检完成，`METAL 1` 代表加速服务已注册。`OPEN` 含自检打开次数。`WINDOWSERVER` 和 `EXIT` 分别是程序载入和退出次数。`SWAP` 与 `COPY` 是显示驱动计数。画面交接后提示消失，单凭这一点不能确认桌面。

`--extended --idle` 与 `--session` 使用 `vsync=60 gop-hw-vblank=0`，保留 CPU 传帧并关闭 DPU 直出。这里的 60 Hz 是软件定时器的配置，没有测量帧率。画面交接后，仅在提交和传输计数均未变化、原 GOP 映射仍有效、诊断区域以外的采样点接近黑色时，右上角才恢复计数。`LOGIN` 和 `FINDER` 分别显示进程的启动次数和退出次数。

900 秒包与带空闲诊断的 420 秒包核对过内核、运行组件和 EFI 内的参数。两者启动参数仅定时值不同，设备树的随机种子和临时芯片标识由构建工具重新生成。不能凭这两次试验断定软件刷新是唯一影响因素。

单核桌面测试的 Fastboot 发送耗时 1.336 秒。macOS 启动服务和桌面共用一个 CPU 核心，临时 Data 卷无法跨重启保留新增的缓存。即使 Metal 已注册，`fb-gpu=0 dpu-direct=0` 仍让 CPU 负责最终传帧。3392 × 2400 的 32 位完整画面约为 31 MiB。尚未采集桌面帧耗时、CPU 占用率或实机 GPU 频率，启动阶段的累计传帧次数不能换算为桌面帧率。

## 离线检查与实机差异

实机提前重启后，用系统镜像的 APFS 写时复制副本、重建后 GPT 的副本和独立的 QEMU 内核检查了挂载后的行为。模拟器使用虚拟串口和只读虚拟存储，电源接口采用 HVC。平板使用 SMC 和实体 UFS。模拟器代码不能打进真机启动包。

- 旧的 4 KiB 页内核为 16 KiB 的栈保留了 12 KiB 保护页，但只按 16 KiB 对齐。模拟启动在加载系统服务时出现 `OSEntitlements.cpp:863` 和 `failed to create OSDictionary copy: 14`。按本机缓存中 UniXNU-sheng 的栈分配方式，`stack-alignment.patch` 将整个分配区对齐到 32 KiB，按启动选定的实际栈大小导出对齐值。保留全部保护页和原有系统校验。修正后的模拟启动未再出现该异常。实机重启原因仍待核对。
- 原启动参数缺少显示注册开关。模拟日志显示 `NativeLegacyDisplay NOT published`。软件显示包启用 GOP 帧缓冲、CPU 传帧、虚拟以太网接口和软件图形适配，禁用 Adreno 加速与 DPU 直出。模拟器已记录 `NativeLegacyDisplay published`、`WindowServer` 和 `loginwindow`。进程出现不能证明有可交互桌面。
- 配对记录在本机 `out/opd2511-storage-read/virtual-volume/test-{3,4,5}/serial.log`。第 3 组出现异常，第 4 组只改栈，第 5 组增加显示参数。后两组均运行至约 180 秒的定时重启。这些日志来自模拟器。实机结果单独列在上表。
- 第 6 组只在模拟器中把定时重启延长到 420 秒。日志 `test-6/serial.log` 显示 WindowServer 打开帧缓冲并查询 Metal 插件，随后三次出现崩溃记录并被重新拉起。未观察到桌面。软件适配器公布的是 `NativeSoftMetal`，包内提供的是 `NativeAdrenoMetal`，还不能从这条差异推定崩溃原因。汇总见本机 `out/opd2511-install/evidence/screen/offline-result.json`。
- 单核 QEMU 对照组 `test-9` 和 `test-10` 使用相同的虚拟内核和软件图形适配器。增加 `vsync=60 gop-hw-vblank=0` 后日志中的频率由 0 变为 60，前 200 秒仍未记录传帧，两组均记录过 WindowServer 以状态 6 退出。实机第 390 秒的照片中已有 32 次传帧调用，最近一次 WindowServer 退出状态为 0。模拟结果不能直接用于判定实机进程崩溃。对照数据在本机 `out/opd2511-install/evidence/screen/vsync-comparison.json`。
- 早期原生图形包启用 Adreno 840 和配套的 arm64e Metal 插件。已核验设备树中的 GPU 型号、微码预留区 `0x9959a000` 至 `0x9959bfff`、固件、插件标识和校验值。选用 HFI 初始档 9（500 MHz）、512 MiB 缓冲池，保留 CPU 传帧，关闭 DPU 直出。QEMU 不模拟实体 Adreno，长期散热与稳定性还需单独验证。
- 额外运行的上游 RamBlock `Test/sparse.cpp` 将超过 2 GiB 的容量视为非法，与当前支持 1 TiB 的解析器有出入。原断言失败。把这个测试副本的越界样本改为 1 TiB 加 4 KiB 后通过，未改上游源码。项目的 RAM 卷回归测试另行检查短读写、分配失败、跨页访问和重启丢弃修改。

## 诊断包与离线检查

以下命令在原构建机的项目根目录执行，核验本地文件和历史写入回执，不访问平板。缺少本机输入时，使用首页的源码检查。带 `--verify-adreno` 的命令检查成品摘要和元数据。`check_board_image.py` 还会从启动镜像中解出内核、设备树和运行组件，检查板级配置和只读边界。

```sh
T=tools/opd2511_16g
python3 -B "$T/launch.py" --verify-adreno --performance gpu-meter
python3 -B "$T/launch.py" --verify-adreno --performance io-buttons
python3 -B "$T/system_ro.py" verify --gpu-paced
python3 -B "$T/system_ro.py" verify --board
python3 -B "$T/system_ro.py" verify --late-panel
python3 -B "$T/system_ro.py" verify --controls
python3 -B "$T/system_ro.py" verify --interactive
python3 -B "$T/system_ro.py" verify --trace-queue
python3 -B "$T/system_ro.py" verify --cancel-guard
python3 -B "$T/system_ro.py" verify --pools
python3 -B "$T/system_ro.py" verify --staged-radio
python3 -B "$T/system_ro.py" verify --session-status
python3 -B "$T/system_ro.py" verify --peach
for mode in io-press io-light io-radio io-combo io-ready io-wake io-trace io-guard io-pools io-fit io-stage io-session io-peach io-data io-reclaim io-desktop io-reason; do
  python3 -B "$T/check_board_image.py" "$mode" || break
done
```

**从 ColorOS 请求进入 Bootloader。** 先完成系统设置并打开 USB 调试，在平板上授权这台 Mac。仅出现 MTP 说明没有 ADB 控制通道。使用已核对的 Android USB 序列号设置 `ANDROID_SERIAL` 后执行下面一条命令。工具只向唯一已授权且型号、固件、启动状态与槽位匹配的设备发送一次 `adb reboot bootloader`，最多等待约一分钟。本机曾报告 `ro.boot.bootreason=bootloader` 却直接回到 ColorOS。这种情况下，停止重复发送请求，手动进入 Bootloader Fastboot。此步骤不会发送启动镜像。

```sh
python3 -B tools/opd2511_16g/launch.py --enter-bootloader "${ANDROID_SERIAL:?请指定已确认的平板序列号}"
```

**在已确认的 Bootloader Fastboot 中试启动。** 建议有人在旁观察屏幕，必要时可按键重启。使用已核验的 USB 口，只连接这一台平板。每次只选一项。若校验失败，先核对实机与本机记录，不要绕过检查。

| 用途 | 单次命令 |
| --- | --- |
| 实测桌面、触控和计数 | `python3 -B tools/opd2511_16g/launch.py --boot-adreno --performance gpu-meter` |
| 实测按键对照，关闭背光控制 | `python3 -B tools/opd2511_16g/launch.py --boot-adreno --performance io-buttons` |
| 修订版按键对照 | `python3 -B tools/opd2511_16g/launch.py --boot-adreno --performance io-press` |
| 队列诊断和手势背光，待确认画面 | `python3 -B tools/opd2511_16g/launch.py --boot-adreno --performance io-trace` |
| 实测桌面、触控和手势背光 | `python3 -B tools/opd2511_16g/launch.py --boot-adreno --performance io-guard` |
| 内存读数和重启原因，关闭无线、背光控制和声音 | `python3 -B tools/opd2511_16g/launch.py --boot-adreno --performance io-reason` |
| 临时卷与纯桌面对照，关闭无线、背光控制和声音 | `python3 -B tools/opd2511_16g/launch.py --boot-adreno --performance io-desktop` |
| 临时卷与桌面状态，关闭背光控制，无线等待手势 | `python3 -B tools/opd2511_16g/launch.py --boot-adreno --performance io-reclaim` |

早期 `--session`、`smp` 和 `touch-debug` 使用 CPU 传帧，`gpu` 允许 CPU 回退，仅保留作历史对照。现在的桌面和外设试验只用 GPU 传帧。

- 记录右上角的最后一个阶段和 `XNU PANIC` 下的原文。只在文字控制台仍可用时显示。看到 `DATA READY` 表示数据卷准备完成，`LAUNCHD LOADED` 表示初始进程已载入。应另外核对桌面与实际交互。
- 看到 `NO TARGET GPT` 或 `NO ROOT IMAGE` 时，先回到 ColorOS 并复核布局或卷头。不要再次分区。不要在同一 Fastboot 会话连续试启动。
- 正常重启仍进入 ColorOS。如果仅在临时启动过程中长时间卡住、黑屏或出现高通 900E，确认没有分区写入后，拔线并同时按住电源与音量上约 10–20 秒，看到 OPPO 标志后松开。无需清数据。

## 本地构建与校验边界

`build.py check` 读取原厂备份副本。它给出的 `free_blocks=0` 和 `simulated_tail` 与 `userdata` 重叠是分区前状态。不要用它推断当前实机布局。挂载前的独立诊断包位于 `out/opd2511-bsd-check/verified/`，其四个 UFS 接口全部关闭。系统包另行编译了只读 UFS 与临时 Data 支持。原生图形包的构建和打包使用 `system_ro.py build --monitor` 与 `system_ro.py pack-adreno --monitor`，延长版的打包命令追加 `--extended`。两个包不能互换。对已经生成的目录只用 `verify`，避免覆盖证据。

八核内核使用 `system_ro.py build --performance`，由 `pack-smp`、`pack-touch` 和 `pack-gpu` 分别打包。输入诊断使用独立输出目录，执行 `system_ro.py build --input-monitor` 和 `system_ro.py pack-touch-debug`。纯 GPU 版本使用 `build --gpu-only` 和 `pack-gpu-only`，或 `build --gpu-paced` 和 `pack-gpu-paced`。现有包和实测记录须保留，重建仅在新的输出环境中进行。

`pack-gpu-convert` 复用 `build --gpu-paced` 的内核。打包前需要独立编译的 NativeMetalV2。基线是 `7b8620cbd28a257d87d67d1ce3298dd4ad7f8911`，按 Phase 7 工作流依次应用 0016 至 0028，然后在独立副本应用 `patches/opd2511-16g/metal-scanout.patch`。本机工作目录为 `out/opd2511-install/evidence/screen/performance/scanout-repro/`，下有 `UniXNU`、`metal-opd` 和 `bundle`。使用 `metal_scanout.py 新文件.tar` 导出原有的 996 项着色器缓存，通过项目 `scripts/build-native-metal-plugin.py --target macos27 --pagesize 4096` 的 `--air-cache-tar`、`--source`、`--out` 和 `--work` 选项指定缓存、驱动源码、输出和工作目录。`pack-gpu-meter` 和 `pack-gpu-cache` 在同一源码基线上继续应用 `patches/opd2511-16g/metal-cached.patch`，对应的独立源码、插件目录是 `metal-cached`、`cache-bundle`。请在新目录构建，保留现有记录。

打包会核对本机构建产物的 SHA-256、4 KiB 代码签名和 CDHash，逐项比较插件文件，只更新驱动、构建信息及资源签名。项目工具 `trust-append-module.py` 将该驱动的 CDHash 加入内存启动包，原有四个模块和 Data 种子按字节核验。重建产物需单独核验，本机记录的摘要只适用于已检查过的文件。

外设内核由 `system_ro.py build --board` 构建，供 `pack-io-lock`、`pack-io-panel` 和 `pack-io-wifi` 使用。延迟背光内核使用 `system_ro.py build --late-panel`，供 `pack-io-late` 和 `pack-io-live` 使用。两类分别输出到 `out/opd2511-storage-read/system-board/` 和 `system-late-panel/`。无线客户端需先有 `system-board` 源码工作区，再运行 `board_wifi.py`，依赖本机 Ath12kWifi 源码和依赖缓存。打包还需要 `inputs/` 中的固件清单、设备树和运行组件。已有输出时请用上面的离线验证命令。

修订版使用 `system_ro.py build --controls`。构建程序先应用原有的板级适配与延迟背光补丁，再核对三个基线源码文件的摘要，应用 `timed-lock.patch`、`panel-readback.patch` 和 `radio-ready.patch`。打包命令为 `system_ro.py pack-io-press`、`pack-io-light`、`pack-io-radio` 或 `pack-io-combo`。打包先用 QEMU 验证缺少目标分区时的退出路径，真机系统启动需单独验证。

原构建机的驱动回放可用 `PYTHONPATH=tools/opd2511_16g python3 -B -m unittest -v test_peach test_controls test_interactive test_queue test_radio_memory test_power_key test_late_panel test_board_wifi test_native.GuardTests`。回放以 `system-late-panel/checkouts` 内的源码为基线，在临时目录应用补丁，模拟定时器、I²C 和无线服务。缺少本机输入时部分用例会跳过或无法编译。新克隆请使用首页的源码检查。

带空闲诊断的独立内核由 `system_ro.py build --monitor --idle` 构建。打包使用 `system_ro.py pack-adreno --monitor --extended --idle`（420 秒）或 `system_ro.py pack-adreno --monitor --session`（900 秒）。本机的成品都已存在，请直接核验。

`root_image.py verify` 复读 Mac 上的完整镜像。`rehearsal.py` 使用原始 GPT 副本验证边界与中断回退。早期的 `opd2511-16g-high` 和 `opd2511-pre-vfs` 不适合真机运行。源码和补丁可以纳入版本控制，系统镜像、设备标识、固件、诊断记录和备份保留在本地。

## 从本机缓存重建挂载前的诊断包

使用 Apple Silicon Mac 上的命令行开发工具、Python 3.11 以上版本、Homebrew 的 LLVM、LLD、dtc（含 fdtget 和 fdtput）、unifdef、CMake、Ninja、QEMU 和 mtools。本机预置缓存未随源码分发，缺少输入时完整构建会停止。完整测试集也依赖本机输入，纯源码验证请使用 `check_source.py`。

| 本地目录 | 用途 |
| --- | --- |
| `inputs/` | 设备与备份索引、实机 FDT、GPU 和触控固件、`references/iceland-4600ec2` 归档与 UEFI 参考树 |
| `out/opd2511-16g/` | 由 `--sources` 指定。含带子模块的 `uefi`、`UniXNU` 本地 Git 仓库及已缓存的公开头文件、IONetworkingFamily、feeds 和 26C5035r kernelcache |
| `../pad5mac/work/` | 由 `--cache` 指定。只读使用 EDK II 和 BaseTools、`host-bin`、`clt-bin`、UniXNU-sheng 和已核对的 Ath12kWifi 对象 |

使用尚不存在的输出目录。构建过程约需数 GiB 的本地空间，保留编译日志和中间文件。以下示例不会覆盖默认成品。

```sh
python3 -B tools/opd2511_16g/build.py build --out out/opd2511-recheck
python3 -B tools/opd2511_16g/build.py verify --out out/opd2511-recheck
```

`rebuild.py` 固定源码版本。固件使用 `uefi-opd2511@85b8a99`、固件与内核共用 Phase 6 的 UniXNU `5bb4488` 和支持内存下限的 DarwinBoot `f4fda81`。对 16 GB 机型独立应用 `patches/opd2511-16g/`，不依赖原项目已无法取得的 `uefi-iceland@c8ba924`。无线驱动使用与本机缓存匹配的 `UniXNU-sheng@632d260` 及 `Ath12kWifi@61c3fac` 接口。

这组命令重建独立的 BSD 诊断包。完整系统的单独流程在 `system_ro.py` 中，依赖已核验的系统卷、实机引导数据、UFS 只读测试记录和本地固件缓存。新构建会有不同的启动随机种子。启动器固定校验的是经过复核的本机镜像，任何重新打包都需要独立验证。
