#pragma once
// Report 2 bit 1 is the existing power button. Bit 4 is local to the driver
// and requests a single Control-Command-Q press/release on keyboard report 1.
struct OpdPowerKey {
    bool armed = false, pressed = false, held = false;
    uint64_t since = 0;
    uint32_t report(bool valid, bool down, uint64_t now, uint64_t threshold) {
        if (!valid) {
            armed = pressed = held = false;
            return 0;
        }
        if (!down) {
            bool tap = armed && pressed && !held && now - since < threshold;
            armed = true;
            pressed = held = false;
            return tap ? 16u : 0u;
        }
        if (!armed) return 0;
        if (!pressed) { since = now; pressed = true; }
        if (now - since >= threshold) held = true;
        return held ? 2u : 0u;
    }
};
