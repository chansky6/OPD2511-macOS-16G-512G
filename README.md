# OPPO Pad 5 Pro 16 + 512 GB 上的 macOS 27.3

本项目在 **[ly666hhh/Mac27-for-OPPOpad5pro](https://github.com/ly666hhh/Mac27-for-OPPOpad5pro)** 的基础上适配国行 OPD2511 16 + 512 GB。起点为上游提交 [8936e6c](https://github.com/ly666hhh/Mac27-for-OPPOpad5pro/commit/8936e6cbc24f44dc9c8bb15bc93ba86bfb665071)。保留上游 Git 历史及[原始 README](README.upstream.md)，感谢原作者和 UniXNU 社区。

**截至 2026-12-30，这台平板已进入 macOS 桌面，能用触控流畅开关苹果菜单。** ColorOS 仍是默认系统。macOS 的系统卷位于独立分区，每次用 Mac 临时引导。未安装永久双启动菜单。

> [!WARNING]
> 这是一台已完成分区和系统卷写入的验证机。上游 12 + 256 GB 的分区范围、槽位和功能表不适用于本机。**切勿运行上游的 `tools/flash_boot_a_tries1.ps1`**，它会写入本机正在使用的 ColorOS A 槽。首次划分空间时已清空并重建用户数据区。日常临时启动无需重新分区、清数据或刷写系统卷。

## 实测进度

| 项目 | 16 + 512 GB 结果 |
| --- | --- |
| 系统 | OPD2511 / OP6546L1，SM8850P。macOS 27.3（26C5035r），4 KiB 页。ColorOS 16.0.10.500 可正常启动。 |
| CPU 与 GPU | 八核对照包实机显示 `CPU 8`。当前桌面包用 Adreno 840 Metal 传帧，关闭 CPU 复制回退。 |
| 显示与触控 | `gpu-meter` 已显示菜单栏和 Dock，NT36536 触控可操作菜单。未测持续帧率或高刷。 |
| 实体按键 | `io-press` 已验证短按电源键后停留在锁屏页。早期按键包长按能打开关机菜单。音量条会出现，格数不变。 |
| 背光 | `io-guard` 真机可用[三指手势](tools/opd2511_16g/README.md#手势背光与无线内存检测)调暗和调亮。控制中心无可用滑块，系统设置中的滑块能动，实际亮度不变。 |
| Wi-Fi | `io-session` 在可操作的桌面上报 `ERR START E-19`。已定位到驱动缺少 WCN7860 设备项。`io-peach` 加入硬件定义和固件加载步骤。见[无线诊断](tools/opd2511_16g/README.md#分阶段无线诊断)。 |
| 数据与时长 | 系统卷只读。Data 修改存放在内存中，重启即丢失。桌面包从内核启动起设置 900 秒重启计时，异常时仍可能卡住或提前重启。 |

[进度、故障与待测项](docs/OPD2511-16G-PROGRESS.md) · [本机启动、恢复与构建说明](tools/opd2511_16g/README.md) · [上游与依赖版本](docs/OPD2511-16G-PROGRESS.md#参考项目与版本)

早期两轮手势背光版都在操作背光前停在壁纸。修正 GPU 请求重试和取消后的计时逻辑后，`io-guard` 已在实机进入桌面，能开关苹果菜单并调节背光。一次成功还不能确定此前停帧的原因。详见[修订记录](docs/OPD2511-16G-PROGRESS.md#外设修订与回归测试)。

## 从源码开始

仓库只提供源码、补丁、测试和文档。系统镜像、固件、原厂备份、设备树快照、个人配置、启动包和真机日志均留在本地。新克隆的仓库可以运行以下离线测试。完整构建和启动还需要匹配的本机输入。

在安装了 Python 3.11 或更高版本及 Clang / Clang++ 的 Mac 上，从仓库根目录执行以下命令。测试用模拟数据检查内存、分区边界、只读保护、图形和按键逻辑，不访问平板。

```sh
python3 -B tools/opd2511_16g/check_source.py
```

如使用原有构建机和已安装的平板，请先阅读[临时启动说明](tools/opd2511_16g/README.md#再次进入已安装的-macos)。首选已实测的 `gpu-meter`。启动仅限这台设备及其匹配的本地镜像，保留原始检查和失败退出逻辑。

## 代码导航

| 路径 | 内容 |
| --- | --- |
| [tools/opd2511_16g/](tools/opd2511_16g/) | 本机内存和固件检查、启动器、系统卷、硬件适配、模拟验证及回归测试 |
| [patches/opd2511-16g/](patches/opd2511-16g/) | UEFI、XNU、UFS、RamBlock、GOP、NativeMetal 和延迟背光补丁 |
| [进度记录](docs/OPD2511-16G-PROGRESS.md) | 每个配置的证据、限制和后续验证顺序 |
| [上游项目说明](README.upstream.md) | 原项目的 12 + 256 GB 记录、目录和致谢。其他阶段文档及工作流按上游原样保留。 |

本仓库沿用各上游作者的署名和适用许可。未为第三方代码或系统镜像新增分发授权。
