"""Run the checks that work from a clean source tree. No device or firmware required."""
import unittest


# Keep this list explicit. Discovery also finds tests for owner-only inputs,
# prebuilt kernels, QEMU guests and physical installation records.
CHECKS = (
    "test_profile.CliTests.test_rebuild_does_not_overwrite_a_previous_run",
    "test_profile.MachineTests",
    "test_profile.LayoutTests.test_rejects_the_256_gb_install_region_inside_coloros",
    "test_profile.LayoutTests.test_inclusive_boundary",
    "test_profile.LayoutTests.test_preview_never_assigns_an_occupied_lba",
    "test_root_image.RootImageTests.test_reader_finds_three_read_only_disks_and_no_flash_target",
    "test_root_image.RootImageTests.test_only_publish_disks_matching_both_manifests_and_apfs_identity",
    "test_handoff.EntryTreeTests.test_window_rejects_a_different_adt_size_or_floor",
    "test_handoff.EntryTreeTests.test_an_early_reset_or_a_late_mount_is_not_a_diagnostic_pass",
    "test_handoff.EntryTreeTests.test_virtual_hardware_adaptation_rejects_unknown_interrupt_layout",
    "test_launch.LaunchTests",
    "test_storage_read.StorageReadTests.test_smp_and_gpu_handoff_keep_the_desktop_boot_guards",
    "test_storage_read.StorageReadTests.test_touch_only_adds_one_integrated_digitizer_to_smp",
    "test_storage_read.StorageReadTests.test_adreno_is_opt_in_and_never_mixed_with_the_software_device",
    "test_gpu_only.GpuOnlyTests.test_idle_does_not_trip_watchdog_and_gpu_stalls_do",
    "test_gpu_only.GpuOnlyTests.test_gpu_only_args",
    "test_metal_scanout.ScanoutTests.test_conversion_uses_strict_paced_kernel_arguments",
    "test_board_io.PeripheralTests.test_buttons_and_panel_only",
    "test_board_io.PeripheralTests.test_button_control_keeps_live_frame_count_and_defers_backlight",
    "test_board_io.PeripheralTests.test_lit_panel_keeps_the_lock_profile_and_excludes_other_controllers",
    "test_power_key.PowerKeyTests",
    "test_late_panel.PanelTests",
    "test_controls.PackageTests",
    "test_interactive.InteractiveTests.test_wallpaper_and_touch_without_new_frames_cannot_start_backlight",
    "test_interactive.InteractiveTests.test_known_bad_radio_address_is_offline_only",
    "test_interactive.InteractiveTests.test_silent_profile_uses_only_ufs_and_a_fixed_size_display_slot",
    "test_interactive.InteractiveTests.test_windowserver_control_changes_only_one_option",
    "test_queue.CounterTests",
    "test_peach.PeachTests",
    "test_ram_data.RamDataTests",
    "test_notice.NoticeTests",
    "test_radio_memory.PoolTests",
    "test_radio_memory.ArenaTests",
    "test_display.DisplayTests",
)


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromNames(CHECKS)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    raise SystemExit(0 if result.wasSuccessful() and not result.skipped else 1)
