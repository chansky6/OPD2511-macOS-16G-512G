"""The peripheral trial must inherit the validated GPU-only, read-only system."""
import unittest
import build
import system_ro as system


def base_args():
    source = build.OUT / "efi-inputs/args.txt"
    if source.is_file():
        return source.read_text()
    return ("smp=0 iceland-gpu=0 gpu-metal=0 svooc=0 usb-pd-9v=0 platform-sleep=0 "
            "window-auto=0 outside-bs=0 outside-splash-tail=0 payload-disk-outside=0")


class PeripheralTests(unittest.TestCase):
    def test_buttons_and_panel_only(self):
        base = base_args()
        first = set(system.performance_args(base, "gpu-cache").split())
        keys = system.performance_args(base, "io-keys")
        active = set(keys.split())
        self.assertLess(len(keys)+70, 1024)
        self.assertEqual(active-first, {"buttons=1", "buttons-sleep=1", "backlight=1", "backlight-control=1"})
        self.assertEqual(first-active, {"window-auto=0", "outside-bs=0", "outside-splash-tail=0",
                                        "payload-disk-outside=0"})
        self.assertTrue({"platform-sleep=0", "svooc=0", "usb-pd-9v=0", "data-persist=0",
                         "opd-root-ro=1", "opd2513-auto-reboot=900", "offline-legacy-cpu-present=0",
                         "fb-gpu=1", "touch=4", "smp=1"} <= active)
        for field in ("buttons=0", "buttons-sleep=0", "wifi=3", "audio=7", "battery=2", "usb=2"):
            with self.assertRaises(ValueError):
                system.performance_args(base+" "+field, "io-keys")

    def test_button_control_keeps_live_frame_count_and_defers_backlight(self):
        base = base_args()
        prior = set(system.performance_args(base, "gpu-meter").split())
        test = set(system.performance_args(base, "io-buttons").split())
        self.assertEqual(test-prior, {"buttons=1", "buttons-sleep=1"})
        self.assertEqual(prior-test, {"outside-splash-tail=0", "window-auto=0"})
        self.assertIn("opgm=1", test)

    @unittest.skipUnless((system.GPU_PACED / system.storage_read.RELATIVE_KERNEL).is_file(),
                         "needs the local GPU kernel and board tree")
    def test_hardware_matches_the_linked_input_path(self):
        import board_io
        meta = board_io.inputs(system.GPU_PACED / system.storage_read.RELATIVE_KERNEL)
        self.assertEqual(meta["keys"], ["power", "volume_up", "volume_down"])
        self.assertEqual(meta["backlight"], ["KTZ8869", "KTZ8869"])
        self.assertFalse(meta["platform_sleep"])

    def test_lock_audio_and_wifi_are_independent_temporary_sessions(self):
        base = base_args()
        prior = set(system.performance_args(base, "io-buttons").split())
        for mode, flags in (("io-lock", set()), ("io-audio", {"adsp=2", "audio=3"}),
                            ("io-wifi", {"wifi=3"})):
            args = system.performance_args(base, mode)
            active = set(args.split())
            self.assertEqual(active-prior, flags | {"oplock=1"})
            self.assertEqual(prior-active, {"outside-bs=0", "payload-disk-outside=0"})
            self.assertLess(len(args)+70, 1024)
            self.assertIn("opgm=1", active)
            for arg in ("oplock=1", "audio=1", "wifi=3", "adsp=2", "bt=2", "battery=1", "backlight=1"):
                with self.assertRaises(ValueError):
                    system.performance_args(base+" "+arg, mode)

    def test_lit_panel_keeps_the_lock_profile_and_excludes_other_controllers(self):
        import board_io
        base = base_args()
        original = system.performance_args(base, "io-lock")
        new = system.performance_args(base, "io-panel")
        self.assertEqual(new, original+" backlight=1 backlight-control=1")
        self.assertLess(len(new)+70, 1024)
        self.assertIn("opgm=1", new.split())
        self.assertIn("oplock=1", new.split())
        self.assertFalse({"wifi", "bt", "audio", "adsp", "battery", "usb"} &
                         {s.partition("=")[0] for s in new.split()})
        self.assertEqual(board_io.profile("io-panel"),
                         dict(board_io.profile("io-lock"), backlight=["KTZ8869", "KTZ8869"]))
