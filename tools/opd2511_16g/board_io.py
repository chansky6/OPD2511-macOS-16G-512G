"""OPD2511 peripheral profiles. Validate the device tree before using the board's MMIO drivers."""
import subprocess

import dma_map
from prepare import require

LATE_MODES = ("io-late", "io-live")
INTERACTIVE_MODES = ("io-ready", "io-wake", "io-trace", "io-guard")
# io-desktop retains the same kernel, EFI layout and reserved DMA pools.
# Only RADIO_MODES may stage radio files or start the worker.
DESKTOP_MODES = ("io-desktop", "io-reason")
DATA_MODES = ("io-data", "io-reclaim", *DESKTOP_MODES)
PEACH_MODES = ("io-peach", *DATA_MODES)
SESSION_RADIO = ("io-session", *PEACH_MODES)
MANUAL_RADIO = ("io-stage", *SESSION_RADIO)
SPLIT_RADIO = ("io-pools", "io-fit", *MANUAL_RADIO)
CANCEL_MODES = ("io-guard", *MANUAL_RADIO)
QUEUE_MODES = ("io-trace", "io-guard", *SPLIT_RADIO)
CONTROL_MODES = (*SPLIT_RADIO, "io-press", "io-light", "io-radio", "io-combo", *INTERACTIVE_MODES)
RADIO_MODES = tuple(m for m in SPLIT_RADIO if m not in DESKTOP_MODES) + ("io-wifi", "io-live", "io-radio", "io-combo")
DEFERRED = (*LATE_MODES, "io-light", "io-combo", *INTERACTIVE_MODES)
PANEL_MODES = ("io-panel", *DEFERRED)
BOARD_MODES = ("io-lock", "io-panel", "io-audio", "io-wifi", *LATE_MODES, *CONTROL_MODES)
CONTROL_KERNEL = "585d5afe6ac4fcb6bcc25bc44fc4c72d15835ea61be3f93b2a600ae0651adb92"
INTERACTIVE_KERNEL = "9b3ab204ed8f22d1de8569a048f79ca00272b36b5b43f0fc1741cd9f29ec4451"
TRACE_KERNEL = "9645a85e45adb6ff755aad3307d35d38eb30ee19c57753dd2004bdb92e31e4b7"
CANCEL_KERNEL = "7dbe3921603a41b65710df5450dbf4ecc18b262a2f96bc07ef4387d004cd7927"
POOL_KERNEL = "2e8e2ab0dc7a09a6cf707ec5de0c72cfec26a6239f67b9fa19e9175f3b90b05f"
SESSION_KERNEL = "b2d8b3ee181370253f58195ea64f2ebb07040da07d3badb5c65bfa20fa9a7d30"
REASON_KERNEL = "d15cf9d46bb72da67cdf6258e7824d2a4b68f12d2f859affde11227757508b01"
DATA_KERNEL = "81374ef6567f51e9883374f26d4a41d8ff320d48b08a763d9a8fde75ae270815"
PEACH_KERNEL = "99c4bf8c6d15497da8574df0f3e4d9fc81f4efb5b06a3dd2b3c75dfc9d346967"
STAGE_KERNEL = "1ab828b04ad804c1ebae460848bdce76963fdc4ccd5e7abd5dbf85929dd1c195"
LATE_KERNEL = "00fdcb83c165d10ba0ac712ed81948d6cea768a82fd10b0db762d37b3690e95f"
MODES = ("io-keys", "io-buttons", *BOARD_MODES)
METER_MODES = ("gpu-meter", "io-buttons", *BOARD_MODES)
BOARD_KERNEL = "d199fa5cc82720592b6b064809828dbb1233ba8482ab89067a467019a0093f16"
UNUSED = ("window-auto=0", "outside-bs=0", "outside-splash-tail=0", "payload-disk-outside=0")
CONTROLS = ("buttons=1", "buttons-sleep=1", "backlight=1", "backlight-control=1")
INTERACTIVE_ARGS = ("bgo=1", "wm=" + "0"*28)
BUTTONS = dict(keys=["power", "volume_up", "volume_down"], backlight=["KTZ8869", "KTZ8869"],
               platform_sleep=False)


def data_limit(mode):
    return (2 if mode in DATA_MODES else 1) << 30


def compression(mode):
    return "lzma" if mode in ("io-audio", "io-fit", *MANUAL_RADIO) else "efi"


def kernel_sha(mode):
    require(mode in BOARD_MODES, "unknown board kernel")
    if mode == "io-guard":
        return CANCEL_KERNEL
    if mode == "io-reason":
        return REASON_KERNEL
    if mode in DATA_MODES:
        return DATA_KERNEL
    if mode == "io-peach":
        return PEACH_KERNEL
    if mode == "io-session":
        return SESSION_KERNEL
    if mode == "io-stage":
        return STAGE_KERNEL
    if mode in SPLIT_RADIO:
        return POOL_KERNEL
    if mode == "io-trace":
        return TRACE_KERNEL
    if mode in INTERACTIVE_MODES:
        return INTERACTIVE_KERNEL
    if mode in CONTROL_MODES:
        return CONTROL_KERNEL
    return LATE_KERNEL if mode in LATE_MODES else BOARD_KERNEL


def dma(mode):
    require(mode in BOARD_MODES, "unknown DMA profile")
    if mode in SPLIT_RADIO:
        from radio_memory import POOLS
        return [list(w) for w in POOLS]
    if mode in RADIO_MODES:
        return [0xb0000000, 0x8000000]
    if mode == "io-audio":
        return [0xac000000, 0x10000]
    return None


def profile(mode):
    if mode not in MODES:
        return None
    if mode in BOARD_MODES:
        out = dict(BUTTONS, backlight=BUTTONS["backlight"][:] if mode in PANEL_MODES else [],
                   lock="Control-Command-Q", sound=mode == "io-audio", wifi=mode in RADIO_MODES)
        if mode in DEFERRED:
            out.update(after_dock=True, minimum_level=96)
        if mode in CONTROL_MODES:
            out.update(timed_lock=True, readback=mode in DEFERRED, wifi_ready_check=mode in RADIO_MODES)
        if mode in INTERACTIVE_MODES:
            out.update(two_finger_hold=True, three_finger_step=128, passive_dma_survey=True)
        if mode == "io-wake":
            out.update(free_wakeup=False)
        if mode in QUEUE_MODES:
            out.update(queue_diagnostics=True, retry_without_vsync=True)
        if mode in CANCEL_MODES:
            out.update(cancel_guard=True)
        if mode in MANUAL_RADIO:
            out.update(manual_radio=mode in RADIO_MODES, three_finger_status=True)
        if mode == "io-reason":
            out.update(reset_notice=True, three_finger_data=True)
        if mode in SESSION_RADIO:
            out.update(session_status=True)
        if mode in PEACH_MODES and mode in RADIO_MODES:
            out.update(wifi_chip="WCN7860 hw2.0", wifi_pci="17cb:110e", qdss_after_aux=True)
        return out
    return dict(BUTTONS, backlight=[]) if mode == "io-buttons" else dict(BUTTONS)


def configure(words, mode):
    require(mode in MODES, "unknown peripheral mode")
    require(not any(w.partition("=")[0] in {
        "buttons", "buttons-sleep", "backlight", "backlight-control", "battery", "wifi",
        "wifi-aj", "audio", "adsp", "usb", "usb-host", "bt", "cpufreq", "oplock", "wm", "bgo", "vm_compressor"} for w in words),
        "unexpected board options")
    require({"svooc=0", "usb-pd-9v=0", "platform-sleep=0", "opd-root-ro=1", "data-persist=0",
             "fb-gpu=1", "offline-legacy-cpu-present=0", "offline-hid-input=1", "touch-hid=1",
             "touch=4", "opd2513-auto-reboot=900", *UNUSED} <= set(words), "wrong panel profile")
    if mode in BOARD_MODES:
        require("opgm=1" in words, "need live frame count")
        add = list(CONTROLS[2:]) if mode in PANEL_MODES else []
        if mode in INTERACTIVE_MODES:
            add = list(INTERACTIVE_ARGS)
        if mode == "io-wake":
            require(words.count("ca-free-wakeup=1") == 1 and "ca-triple-buffer=1" in words,
                    "missing base WindowServer timing")
            words = ["ca-free-wakeup=0" if w == "ca-free-wakeup=1" else w for w in words]
        if mode in RADIO_MODES:
            add.append("wifi=3")
        if mode == "io-data":
            # The VM volume is on the volatile Data disk. Keep compression in RAM.
            add.append("vm_compressor=2")
        if mode == "io-audio":
            add.extend(["adsp=2", "audio=3"])
        return [w for w in words if w not in UNUSED] + list(CONTROLS[:2]) + ["oplock=1"] + add
    if mode == "io-buttons":
        require("opgm=1" in words, "need live frame count")
        return [w for w in words if w not in ("outside-splash-tail=0", "window-auto=0")] + list(CONTROLS[:2])
    return [w for w in words if w not in UNUSED] + list(CONTROLS)


def read(node, prop, fmt="x"):
    output = subprocess.check_output(["fdtget", "-t"+fmt, dma_map.FDT, node, prop], text=True).strip()
    return output if fmt == "s" else [int(v, 16) for v in output.split()]


def inputs(kernel, mode="io-keys"):
    dma_map.reserved_fdt()
    spmi = "/soc/arbiter@c400000"
    bus = spmi + "/spmi@c426000"
    require(read(spmi, "compatible", "s") == "qcom,canoe-spmi-pmic-arb" and read(spmi, "qcom,ee") == [0]
            and read(spmi, "reg") == [0,0xc400000,0,0x3000,0,0xc900000,0,0x400000,
                                      0,0xc4c0000,0,0x400000,0,0xc403000,0,0x8000]
            and read(bus, "reg") == [0,0xc426000,0,0x4000,0,0xc8c0000,0,0x10000,0,0xc42a000,0,0x8000],
            "wrong PMIC controller")
    for key, bit, code in (("pwrkey", 7, 116), ("resin", 6, 115)):
        node = bus + "/pmk8850@0/pon_hlos@1300/" + key
        require(read(node, "interrupts") == [0, 0x13, bit, 3] and read(node, "linux,code") == [code],
                "unexpected PMIC button")
    gpio = read(bus + "/pmh0101@1/pinctrl@8800", "phandle")
    require(read("/soc/gpio_keys/vol_down", "gpios") == gpio + [6, 1] and
            read("/soc/gpio_keys/vol_down", "linux,code") == [114], "volume down GPIO mismatch")
    for addr, role in ((0x1984000, "master"), (0x1988000, "salve")):
        # 'salve' is the literal compatible string used by the vendor tree.
        node = f"/soc/qcom,qupv3_3_geni_se@19c0000/i2c@{addr:x}"
        chip = node + "/ktz8869@11"
        require(read(node, "reg") == [addr, 0x4000] and read(node, "status", "s") == "ok" and
                read(chip, "reg") == [0x11] and read(chip, "compatible", "s") == "ktz8869-i2c-" + role,
                "backlight controller mismatch")
    symbols = subprocess.check_output(["llvm-nm", "--defined-only", kernel], text=True)
    require(all("_"+name in symbols for name in ("iceland_buttons_probe", "iceland_power_probe",
                "iceland_backlight_probe", "iceland_hid_probe", "native_buttons_set_sink")),
            "unlinked board input path")
    obj = kernel.parents[1] / "tree/build/native-legacy-display/touch/NativeHidInput.late.o"
    require("_native_buttons_set_sink" in subprocess.check_output(["llvm-nm", "-u", obj], text=True),
            "buttons not connected to HID")
    raw = kernel.read_bytes()
    require(all(word.partition("=")[0].encode()+b"\0" not in raw for word in UNUSED),
            "kernel now consumes a loader-only option")
    require(bytes.fromhex("8502050c0940093009e909ea") in raw, "missing consumer key report")
    return profile(mode)
