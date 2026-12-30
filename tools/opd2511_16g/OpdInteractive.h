#pragma once
#include "OpdPanel.h"

// One sample every 500 ms. Process creation and wallpaper swaps are insufficient.
// Require an idle sample, a two-finger hold, release, HID activity and a fresh swap.
struct OpdGesture {
    OpdPanelGate desktop{};
    unsigned held = 0, wait = 0;
    bool armed = false;
    uint32_t firstReport = 0;
    uint64_t lastFrame = 0;

    bool ready(bool live, uint64_t frame, bool failed, unsigned fingers, uint32_t reports) {
        if (!desktop.ready(live, frame, failed) || fingers > 2 || frame < lastFrame) {
            armed = false;
            wait = held = 0;
            return false;
        }
        if (!armed) {
            armed = !fingers;
            return false;
        }
        if (fingers == 2 && !wait) {
            if (!held) firstReport = reports;
            lastFrame = frame;
            if (++held > 20) { held = 0; armed = false; }
        } else if (held >= 5 && ++wait <= 12) {
            if (!fingers && reports != firstReport && frame > lastFrame) {
                armed = false;
                held = wait = 0;
                return true;
            }
        } else {
            held = wait = 0;
            armed = !fingers;
        }
        return false;
    }
};

// Diagnostic control independent of the macOS slider. Sampled by the I2C work
// loop every 250 ms. All three fingers must lie in the same outer third.
struct OpdBrightnessStep {
    int last = 0;
    unsigned samples = 0;
    bool released = false;
    int direction(unsigned count, int y) {
        if (!count) released = true;
        int step = !released || count != 3 || y < 0 || y >= 20320 ? 0 :
                   y < 6773 ? 1 : y >= 13547 ? -1 : 0;
        if (!step || step != last) samples = 0;
        last = step;
        if (!step || ++samples < 5) return 0;
        released = false;
        return step;
    }
    static unsigned nextLevel(int current, int step) {
        if (current < 96 || current > 2047 || (step != 1 && step != -1)) return 0;
        int next = current + 128 * step;
        if (next < 96) next = 96;
        if (next > 2047) next = 2047;
        return next == current ? 0u : (unsigned)next;
    }
};
