#pragma once
// Only the owner of a completed scanout may display the diagnostic row.
// A panic must never wait for the compositor, allocate, or expose private text.
bool opd2511_notice(unsigned);
bool
opd2511_notice(unsigned event)
{
    static const char *const labels[] = {
        "", "RESET GPU STOP", "RESET XNU PANIC", "RESET SYSTEM REQUEST", "TIMER DUE"
    };
    if (event >= sizeof(labels)/sizeof(*labels) || opd2511_observation != 1 ||
        __atomic_exchange_n(&opd_offer_guard, 1u, __ATOMIC_ACQUIRE)) return false;
#define OPD_SAMPLE(x) __atomic_load_n(&(x), __ATOMIC_ACQUIRE)
    bool drawn = false;
    uint64_t offered = OPD_SAMPLE(native_gop_gpu_offers);
    uint64_t done = OPD_SAMPLE(native_gop_gpu_completions);
    uint64_t failed = OPD_SAMPLE(native_gop_gpu_failures);
    if (done && done <= offered && offered - done == failed && (!failed || event == 1) &&
        !OPD_SAMPLE(native_gop_gpu_abandoned)) {
        if (event) {
            drawn = opd2511_wifi_row(labels[event]);
        } else {
            char text[64];
            uint64_t free_bytes = (uint64_t)OPD_SAMPLE(vm_page_free_count) * PAGE_SIZE;
            uint64_t swap_bytes = (uint64_t)OPD_SAMPLE(vm_swapfile_total_segs_used) *
                OPD_SAMPLE(compressed_swap_chunk_size);
            snprintf(text, sizeof(text), "DATA%u CAP%u OOM%u FREE%u SW%u E%u",
                OPD_SAMPLE(opd_ram_peak), OPD_SAMPLE(opd_ram_cap), OPD_SAMPLE(opd_ram_oom),
                (unsigned)(free_bytes >> 20), (unsigned)(swap_bytes >> 20),
                (unsigned)OPD_SAMPLE(native_ram_block_failures));
            drawn = opd2511_wifi_row(text);
        }
    }
#undef OPD_SAMPLE
    __atomic_store_n(&opd_offer_guard, 0u, __ATOMIC_RELEASE);
    return drawn;
}
