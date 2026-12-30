"""Start the installed OPD2511 system once via Fastboot. Never write a partition or change slots."""
import argparse
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time

from gpu_only import CACHED_MODES, CONVERT_MODES, GPU_MODES, PACED_MODES
from prepare import BUILD, ROOT, require
import board_io

TRANSFER = ROOT / "out/opd2511-install/physical/tool35"
PACKAGE = ROOT / "out/opd2511-storage-read/system-display/candidate"
SHA = "5c7065f229bb893f8280c1e7ca6e428b7389f9f5093c71d544eed9f803032943"
ADRENO_PACKAGE = ROOT / "out/opd2511-storage-read/system-gpu-abi/adreno"
ADRENO_SHA = "de0ef015028aad79022da8f0fc5bac0f77ba2b592aef32f743526517f0f10618"
ADRENO_KERNEL = "9c38255443901051c43290744a743d1cb697a1437baf2bd252e9476de7a3e205"
EXTENDED_SHA = "96bc98f54f5ae32a933a10b7cd8a60418b45ffda215c6b668e8adb96a88c5bf3"
IDLE_PACKAGE = ROOT / "out/opd2511-storage-read/system-idle-panel/adreno-420"
IDLE_SHA = "c9766f652b55da624e61a25e89b1b74f6224b7518f9a61a7920d29c946b22c4c"
IDLE_KERNEL = "22f310755b6000115f36a929f71b1fa6cf7e4b81cd83443c61fd29e066073e45"
SESSION_SHA = "10ac3cd86aad6b119e6d759d91faaac5087b8a6356984969c56e3ec4a193a0e7"
PERF_BASE = ROOT / "out/opd2511-storage-read/system-performance"
PERF_KERNEL = "9d39207c548b876eddee9b709a483a63062a86e88614d52543005588481d7cd5"
INPUT_BASE = ROOT / "out/opd2511-storage-read/system-input"
GPU_ONLY_BASE = ROOT / "out/opd2511-storage-read/system-gpu-only"
PACED_BASE = ROOT / "out/opd2511-storage-read/system-gpu-paced"
BOARD_BASE = ROOT / "out/opd2511-storage-read/system-board"
LATE_BASE = BOARD_BASE.with_name("system-late-panel")
CONTROL_BASE = BOARD_BASE.with_name("system-controls")
INTERACTIVE_BASE = BOARD_BASE.with_name("system-interactive")
TRACE_BASE = BOARD_BASE.with_name("system-trace")
CANCEL_BASE = BOARD_BASE.with_name("system-cancel")
POOL_BASE = BOARD_BASE.with_name("system-pools")
STAGE_BASE = BOARD_BASE.with_name("system-staged")
SESSION_BASE = BOARD_BASE.with_name("system-session")
PEACH_BASE = BOARD_BASE.with_name("system-peach")
DATA_BASE = BOARD_BASE.with_name("system-data")
REASON_BASE = BOARD_BASE.with_name("system-reason")
PACED_KERNEL = "2b70cd9fc9079ce38dc28ef65edbff03486a47fb55d959db7abef8f85871fdc7"
GPU_ONLY_KERNEL = "396775010515c832f68c728bf2fb3f277c844ee94f8aa98a555fdd5850afb5dc"
INPUT_KERNEL = "fe7156e4519fc0b6161006e9200cdf1d06e61d8b8d25bb479eae54b46bd23ae1"
PERF_SHA = {
    "io-reason": "5b07c608e77cca42b06c6aabbded7e81ac4934836ec8b68952035635ca85588b",
    "io-desktop": "4faf5d33415ba05a2726dff6ba812f4f8fc5621a6b996d4c281a56f2efb5fd5e",
    "io-reclaim": "a39a8140ba80afdbb84047f6ee93ed1b7ba179131b485880c5282feefe854397",
    "io-data": "081e1c5f180fb3e495930d283fbce7e0f3e0e8c1511918ffcbded86534ae1f11",
    "io-peach": "a0431cc17b97073cd118aecf0acd6ab1a77daeed89f868ab92eb126c723ef0d4",
    "io-session": "ba2cd941bde4bffefea3bf115767fbc2978322161e910b934c1b44cca5f990cc",
    "io-stage": "f4bbfed13ddb44b43797e6c77b74da4b6ab2409d0cbaba550984801a293faef7",
    "io-fit": "627075a80736cb108746dbc825d24a3b004262b2dfd8b6226ce3d2bfd74924d2",
    "io-guard": "32581cd781f931e2d086d68142a8db4bdfea2e85ae736879deea501f86358d85",
    "io-pools": "ffbef5ee661a9fd425126442cd8141a85fab08fd38c8a8e81f6956f5e8bfa491",
    "io-ready": "1f6999ac55daaeb9672256c3bf2575be544a6034ad2929b892d95f9552a1d2fe",
    "io-wake": "77e0a0f04186cbd192ea49b95524f4fc9a0a6499ceffc8ad01ec01e1f0152a12",
    "io-trace": "7dbc16dd10f73800003849c276241693b1f77b5f8881077c9a5873870bd3ae35",
    "smp": "59977e91da8c55c1edd5c72a21546197de3dd9a5170ff0b9839400be980ba167",
    "touch": "e88b55cea4b2e18515647a3258ecca9b198fa7c29c0da8fe6226d4e9b66fc56c",
    "touch-debug": "d1ea7741b36cb5958b134084dac939dfaa32a22d812506e513d319adef94b445",
    "gpu": "9c862ddcb99ee6492f18af9743ce4bcf4555d65a564d323a6ab01b9f5b9aa9b1",
    "gpu-only": "5b9b7daffa466176866752621a227e0f37a6f89eda45f0f5f5682430ceddb794",
    "gpu-paced": "e369b646afb363e7b589deb5f40aa14100398517ce37ff63612ad6cfe675b6da",
    "gpu-convert": "ff96a72d6eeddf9effceb9aa8dd7863cb412deb62e04164b554156e81adb05b6",
    "gpu-meter": "2278a8043fab6e63de43c3f62ce796a192a9968d3a740591961de9fb855cdeee",
    "gpu-cache": "9f232247e1f0596d87e7a75a89e855227ed1ea7a843c2a1376e7b54fb38a811d",
    "io-keys": "8868def4a7e2565ebef8faacb063f181406aa3ce3081ec9f0b87816cfe400bf6",
    "io-buttons": "a88a4a64358e50d090e4d6eb91d50f1d551c6d93127c0c3d3ecbd183d51ac9da",
    "io-audio": "6649ceec94fa6dbf32342cba5efe453a60f73e6248a8a165cb13346b560655f7",
    "io-lock": "f604eb50843ed3992e1b2beb053a14edaff7a37e82cc3d48ec3d89ad65cbb5a1",
    "io-panel": "c8cdb2ba90ae54289a51fad485799bc4c1d8d079bb0d33dbd112569d7419f4fc",
    "io-late": "0d67b87ca35dacd85aa11dede429d2d4b682ce41584f3aba1a598c4ceede0a93",
    "io-live": "f1a5c6419139ffb2ca3dba126ee4714783e27945326ac19175dedf4e20ba1128",
    "io-wifi": "9115510192eb0a12a38dc12c45436934a12e13611c0d04ffb569a2b2ad705bba",
    "io-light": "9aa916ce4c20ce50958dde85d4a450cb2ac0e8eaa37ca5815f04b21ab0ac504e",
    "io-radio": "3657e69874fbbf509069484f36dd2bfad532f46ed3c17cb59fc83510465771c0",
    "io-press": "fce2ffe92776ba893fe746a077904869606c1a0251df79a9f2ab4411b349a953",
    "io-combo": "5ea47f7da703af55ad090ca1cb1b536933965cfcbc891871f38f77a3078a8281",
}
ROOT_SHA = "221d18c76ccd6bcc0ec9141508ef109a254783d029b04e3401993450440ccc7a"
SERIAL = "0000000000000000"
FLAGS = {"product":"canoe", "current-slot":"a", "unlocked":"yes", "is-userspace":"no",
         "slot-successful:a":"yes", "slot-unbootable:a":"no", "slot-unbootable:b":"yes",
         "partition-type:unixnu":"raw"}
SIZES = {"boot_a":0x6000000, "boot_b":0x6000000, "super":0x3df000000,
         "userdata":0x5a70c14000, "unixnu":0x1800000000}
COLOROS = {"ro.product.model": "OPD2511", "ro.product.device": "OP6546L1",
           "ro.soc.model": "SM8850P", "ro.build.display.id": BUILD,
           "ro.boot.slot_suffix": "_a", "sys.boot_completed": "1"}


def check_adb(serial, listing):
    require(re.fullmatch(r"[a-zA-Z0-9]+", serial), "expected a USB serial")
    lines = [s.split() for s in listing.splitlines() if s.strip()]
    require(lines == [["List", "of", "devices", "attached"], [serial, "device"]],
            "expected only the authorized tablet in adb devices")


def bootloader_command(serial, listing, props):
    check_adb(serial, listing)
    require(all(props.get(k) == v for k, v in COLOROS.items()), "ColorOS identity or slot changed")
    return ["adb", "-s", serial, "reboot", "bootloader"]


def enter_bootloader(serial):
    """Exactly one reboot request. Never send a boot payload on reconnect."""
    def read(*cmd):
        return subprocess.check_output(cmd, text=True, timeout=8)

    require(not read("fastboot", "devices").strip(), "already in Fastboot or another device present")
    check_adb(serial, read("adb", "devices"))
    props = {k: read("adb", "-s", serial, "shell", "getprop", k).strip() for k in COLOROS}
    command = bootloader_command(serial, read("adb", "devices"), props)
    subprocess.run(command, check=True, timeout=12)
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if read("fastboot", "devices").strip():
            return inspect()
        time.sleep(1)
    raise TimeoutError("Bootloader was not detected. No further reboot requested.")


def check_transfer(log, code):
    require(code == 0 and "FAILED" not in log and "error:" not in log
            and "Finished. Total time:" in log, "Fastboot transfer incomplete")
    lines = [line for line in log.splitlines() if line.strip()]
    require(len(lines) >= 3 and len(lines)%2 and lines[-1].startswith("Finished."),
            "unexpected transfer log")
    n = len(lines)//2
    for i in range(n):
        require(re.match(rf"Sending sparse 'unixnu' {i+1}/{n} \(\d+ KB\)\s+OKAY",lines[2*i])
                and re.match(r"Writing 'unixnu'\s+OKAY",lines[2*i+1]), "unverified sparse chunk")
    return n


def check_device(actual):
    for key,value in FLAGS.items():
        require(actual.get(key) == value, "unexpected " + key)
    for key,size in SIZES.items():
        require(int(actual.get("partition-size:"+key) or "0",0) == size, "wrong " + key)
    require(int(actual.get("max-download-size") or "0",0) >= 64 << 20, "download limit")
    for key in ["is-logical:unixnu","has-slot:unixnu"]:
        require(actual.get(key) in (None,"no"),"wrong partition type")


def transport():
    items = subprocess.check_output(["fastboot","devices","-l"], text=True, timeout=7).split()
    require(len(items)==3 and items[:2]==[SERIAL,"fastboot"] and
            items[2] in ("usb:17825792X","usb:18874368X","usb:2097152X","usb:1048576X"),
            "connect only the target bootloader")
    return items[2]


def inspect():
    port = transport()
    facts = {}
    keys = [*FLAGS, *("partition-size:"+s for s in SIZES),
            "max-download-size", "is-logical:unixnu", "has-slot:unixnu"]
    for key in keys:
        cmd = ["fastboot","-s",SERIAL,"getvar",key]
        query = subprocess.run(cmd, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=8)
        facts[key] = next((s[len(key)+1:].strip() for s in query.stdout.splitlines()
                           if s.startswith(key+":") and not query.returncode), None)
    check_device(facts)
    require(transport()==port, "device changed")
    return facts


def profile(adreno, extended, idle=False, session=False, performance=None):
    if performance is not None:
        require(adreno and performance in PERF_SHA and not (extended or idle or session),
                "select a single performance profile")
        base = {"touch-debug": INPUT_BASE, "gpu-only": GPU_ONLY_BASE,
                **dict.fromkeys(PACED_MODES, PACED_BASE),
                **dict.fromkeys(board_io.BOARD_MODES, BOARD_BASE),
                **dict.fromkeys(board_io.LATE_MODES, LATE_BASE),
                **dict.fromkeys(board_io.CONTROL_MODES, CONTROL_BASE),
                **dict.fromkeys(board_io.INTERACTIVE_MODES, INTERACTIVE_BASE),
                "io-trace": TRACE_BASE, "io-guard": CANCEL_BASE,
                "io-pools": POOL_BASE, "io-fit": POOL_BASE,
                "io-stage": STAGE_BASE, "io-session": SESSION_BASE,
                "io-peach": PEACH_BASE, **dict.fromkeys(board_io.DATA_MODES, DATA_BASE),
                "io-reason": REASON_BASE}.get(performance, PERF_BASE)
        return base / performance, PERF_SHA[performance], 900
    if session:
        require(adreno and not (extended or idle), "pick the 900-second Adreno session alone")
        return IDLE_PACKAGE.with_name("adreno-900"), SESSION_SHA, 900
    if idle:
        require(adreno and extended, "idle panel requires extended Adreno run")
        return IDLE_PACKAGE, IDLE_SHA, 420
    if extended:
        require(adreno, "extended run requires the GPU package")
        return ADRENO_PACKAGE.with_name("adreno-420"), EXTENDED_SHA, 420
    if adreno:
        return ADRENO_PACKAGE, ADRENO_SHA, 180
    return PACKAGE, SHA, 180


def check_package(report, *, adreno=False, extended=False, idle=False, session=False, performance=None):
    _, digest, timer = profile(adreno, extended, idle, session, performance)
    panel = idle or session or bool(performance)
    strict = performance in GPU_MODES
    copy = performance == "gpu" or strict
    paced = performance in PACED_MODES
    debug = performance == "touch-debug"
    require(report.get("performance") == performance, "wrong performance package")
    require(report.get("controls") == board_io.profile(performance),
            "wrong hardware controls")
    if performance in board_io.BOARD_MODES:
        require("board_dma" in report and report["board_dma"] == board_io.dma(performance)
                and report.get("dma") == "0xc5000000"
                and report.get("compression") == board_io.compression(performance),
                "wrong peripheral DMA or compression")
    else:
        require("board_dma" not in report and "compression" not in report, "unexpected board payload")
    require(report.get("input_monitor", False) is debug, "wrong input monitor")
    require(report.get("ca_pacing", False) is paced and report.get("stop_screen", False) is paced,
            "wrong GPU pacing or stop screen")
    digitizer = ({"controller": "NT36536", "coords": [24000, 33920], "firmware_bytes": 258048,
                  "stage": 4, "hid": "combined"} if performance == "touch" or debug or strict else None)
    require(report.get("touch") == digitizer, "unexpected touch controller or HID mode")
    if performance:
        require(report.get("spi_ipi") is True and report.get("cpu_fallback") is (not strict)
                and report.get("gpu_watchdog", False) is strict
                and report.get("direct_scanout") is False and report.get("gpu_copy") is copy
                and report.get("early_retire") is (False if copy else None),
                "unexpected SMP, GPU or fallback mode")
    require(report["temporary"] == digest and report.get("auto_reboot_s", 180) == timer
            and report["simulated_no_volume_reset"] is True
            and report["temporary_data"] is True and report["storage"] == "read-only SHNGROOT"
            and report["ram_data_limit_bytes"] == board_io.data_limit(performance)
            and report["write_target"] is None
            and report["flash_ready"] is False and report["emulation"] is False
            and report["boot_panel"] is True and report["stack_guard_alignment"] is True
            and report["framebuffer"] == ("GOP GPU only" if strict else
                                          "GOP GPU with CPU fallback" if copy else "GOP CPU"),
            "unexpected boot package profile")
    gpu = report.get("adreno")
    require(report.get("idle_panel", False) is (panel and not strict), "unexpected idle panel")
    if panel:
        require(report.get("software_vsync_hz") == 60 and report.get("hardware_vblank") is False,
                "incorrect refresh source")
    if adreno:
        kernel = (board_io.kernel_sha(performance) if performance in board_io.BOARD_MODES else
                  PACED_KERNEL if paced else GPU_ONLY_KERNEL if strict else INPUT_KERNEL if debug else PERF_KERNEL if performance else
                  IDLE_KERNEL if panel else ADRENO_KERNEL)
        require(report.get("graphics_monitor") is True and report.get("boot_cpus") == (8 if performance else 1)
                and report.get("kernel") == kernel,
                "wrong CPU topology or graphics monitor")
        require(report.get("gmu_callback_verified") is True, "untested Adreno GMU callback ABI")
        expected = {"plugin":"NativeAdrenoMetal", "chip":"44050a01",
                    "region":[0x9959a000, 8192], "hardware_tested":False,
                    "sha256":"8c21a602e386da0eb738e83fb8553af51bc5e6012db28a8d1c4478ff0d78e4c9"}
        if performance in CONVERT_MODES:
            from metal_scanout import PLUGIN_SHA, CACHED_SHA
            expected.update(sha256=PLUGIN_SHA,
                            scanout_formats=["BGRX8888", "RGBA16F_LINEAR", "RGBA16F_ENCODED"])
            if performance in CACHED_MODES:
                expected.update(sha256=CACHED_SHA, source_cache=4, meter=performance in board_io.METER_MODES)
        require(gpu == expected, "wrong hardware GPU package")
    else:
        require(gpu is None, "hardware GPU requires explicit selection")


def validate(*, adreno=False, extended=False, idle=False, session=False, performance=None):
    result = json.loads((TRANSFER/"flash-status.json").read_text())
    require(result["sha256"] == ROOT_SHA and result["target"] == "unixnu" and
            not result["boot_slots_written"], "wrong transfer record")
    n = check_transfer((TRANSFER/"unixnu.log").read_text(), result["exit_code"])
    require(n == 33, "unexpected transfer count")
    package, _, _ = profile(adreno, extended, idle, session, performance)
    report = json.loads((package/"report.json").read_text())
    check_package(report, adreno=adreno, extended=extended, idle=idle, session=session, performance=performance)
    image = package / "device/temporary.img"
    require(not image.is_symlink() and 0 < image.stat().st_size < 64 << 20
            and hashlib.sha256(image.read_bytes()).hexdigest() == report["temporary"],
            "unexpected boot payload")
    return n


def boot(*, adreno=False, extended=False, idle=False, session=False, performance=None):
    if performance in board_io.RADIO_MODES:
        require(performance == "io-reclaim",
                "earlier EFI, radio and RAM Data trials are offline only")
    if performance in board_io.SPLIT_RADIO:
        from radio_memory import check_local
        check_local()
    n = validate(adreno=adreno, extended=extended, idle=idle, session=session, performance=performance)
    package, sha, timer = profile(adreno, extended, idle, session, performance)
    panel = idle or session or bool(performance)
    image = package / "device/temporary.img"
    facts = inspect()
    folder = TRANSFER / datetime.now().astimezone().strftime("trial-%Y%m%d-%H%M%S")
    folder.mkdir(mode=0o700)
    (folder/"checked.json").write_text(json.dumps(
        dict(chunks=n, device=facts, sha256=sha, adreno=adreno, graphics_monitor=adreno,
             auto_reboot_s=timer, idle_panel=panel and performance not in GPU_MODES,
             software_vsync_hz=60 if panel else None,
             performance=performance, gpu_copy_requested=performance == "gpu" or performance in GPU_MODES,
             gpu_only=performance in GPU_MODES, ca_pacing=performance in PACED_MODES,
             gpu_conversion=performance in CONVERT_MODES, gpu_meter=performance in board_io.METER_MODES,
             controls=board_io.profile(performance),
             touch_requested=performance in ("touch", "touch-debug", *GPU_MODES),
             input_monitor=performance == "touch-debug",
             smp_requested=bool(performance)), indent=2))
    print(folder, flush=True)
    response = subprocess.run(["fastboot","-s",SERIAL,"boot",image],text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT,timeout=60)
    (folder/"temporary-boot.log").write_text(response.stdout)
    print(response.stdout,flush=True)
    response.check_returncode()


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--boot",action="store_true",help="send the temporary read-only EFI image")
    action.add_argument("--verify-adreno",action="store_true",help="check the local GPU package only")
    action.add_argument("--boot-adreno",action="store_true",help="boot once with the Adreno 840 driver")
    parser.add_argument("--extended", action="store_true", help="use the 420-second Adreno package")
    parser.add_argument("--idle", action="store_true", help="extended Adreno with 60 Hz software refresh and idle diagnostics")
    parser.add_argument("--session", action="store_true", help="900-second Adreno run with software refresh and idle diagnostics")
    parser.add_argument("--performance", choices=tuple(PERF_SHA),
                        help="eight CPUs and Metal. gpu-cache uses GPU-only presentation. gpu-meter adds a frame counter")
    action.add_argument("--enter-bootloader", metavar="ANDROID_SERIAL",
                        help="request one reboot from authorized ColorOS and check Fastboot only")
    args = parser.parse_args()
    if args.performance and (args.extended or args.idle or args.session or not (args.boot_adreno or args.verify_adreno)):
        parser.error("--performance requires only --verify-adreno or --boot-adreno")
    if args.session and (args.extended or args.idle or not (args.boot_adreno or args.verify_adreno)):
        parser.error("--session requires --boot-adreno or --verify-adreno, without --extended or --idle")
    if args.extended and not (args.boot_adreno or args.verify_adreno):
        parser.error("--extended requires --boot-adreno or --verify-adreno")
    if args.idle and not args.extended:
        parser.error("--idle requires --extended")
    if args.enter_bootloader:
        print(json.dumps(enter_bootloader(args.enter_bootloader), indent=2))
    elif args.boot or args.boot_adreno:
        boot(adreno=args.boot_adreno, extended=args.extended, idle=args.idle, session=args.session,
             performance=args.performance)
    else:
        print(validate(adreno=args.verify_adreno, extended=args.extended, idle=args.idle,
                       session=args.session, performance=args.performance),
              "chunks verified against Fastboot acknowledgements")
