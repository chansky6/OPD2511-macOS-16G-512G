// Exercise the stock packet parser and the actual landscape-to-HID conversion.
// Fake only the SPI input, the report transport, and the presence of an event driver.
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstring>
extern "C" {
#include "IcelandNvtProtocol.h"
#include "IcelandTouchBoard.h"
}
#include "publish.inc"

static uint8_t packet[NVT_COORD_BUF_LEN], reportBytes[62];
static int transfer(void *, const uint8_t *tx, uint8_t *rx, size_t n) {
    if (!rx) return n == 3 && tx[0] == 0xff ? 0 : -1;
    assert(n == sizeof packet + 2);
    memcpy(rx + 2, packet, sizeof packet);
    return 0;
}

static void send() {
    static uint8_t scratch[NVT_TRANSFER_LEN + 8], rx[NVT_READ_MAX + 4];
    nvt_bus bus{nullptr, transfer, nullptr};
    nvt_chip chip{};
    chip.bus = &bus;
    chip.scratch = scratch;
    chip.rxbuf = rx;
    nvt_finger fingers[NVT_MAX_FINGERS]{};
    uint8_t raw[NVT_COORD_BUF_LEN];
    unsigned count = 0;
    assert(!nvt_read_coords_nt36536(&chip, fingers, &count, raw));
    publishFingers(fingers, count, 1, 0, nullptr, nullptr);
}

namespace edge { unsigned native_touch_hid_multi[3]{}; }
struct NativeHidInput {
    static bool hasEventDriverCached() { return true; }
#include "report.inc"
        static_assert(sizeof report == sizeof reportBytes);
        memcpy(reportBytes, report, sizeof report);
        ++native_touch_hid_reports;
    }
};

static void finger(unsigned slot, unsigned id, unsigned state, unsigned x, unsigned y) {
    auto f = packet + slot * 6;
    f[0] = (id << 3) | state;
    f[1] = x >> 8; f[2] = x;
    f[3] = y >> 8; f[4] = y;
}

int main(int argc, char **argv) {
    assert(argc == 2);
    static uint8_t image[258048 + 128];
    FILE *in = fopen(argv[1], "rb");
    assert(in && !fseek(in, 0x50, SEEK_SET) && fread(image, 1, sizeof image, in) == sizeof image);
    fclose(in);
    nvt_fw fw{};
    assert(!nvt_fw_parse_nt36536(&fw, image, sizeof image) && fw.count == 4);
    const unsigned destinations[] = {0, 0x100000, 0x1159a0, 0x115aa0};
    for (unsigned i = 0; i < fw.count; ++i) {
        const auto &p = fw.part[i];
        assert(p.sram_addr == destinations[i] && uint64_t(p.bin_addr) + p.size + 1 <= 258048);
    }
    NativeHidInput input;
    native_touch_set_sink([](void *p){ static_cast<NativeHidInput *>(p)->touchSend(); }, &input);
    finger(0, 1, 1, 23999, 0);             // top left, USB-C right
    finger(1, 7, 1, 0, 33919);             // bottom right
    finger(2, 5, 5, 1000, 1000);           // palm
    send();
    const uint8_t first[] = {3, 3,1,0,0,0,0, 3,7,255,127,255,127};
    assert(!memcmp(reportBytes, first, sizeof first) && reportBytes[61] == 2);
    finger(0, 1, 3, 23999, 0);             // release #1 as #7 moves to the center
    finger(1, 7, 2, 12000, 16960);
    send();
    assert(reportBytes[1] == 3 && reportBytes[2] == 7);
    for (unsigned i = 3; i <= 5; i += 2) {
        unsigned axis = reportBytes[i] + 256u * reportBytes[i + 1];
        assert(axis >= 16380 && axis <= 16386);
    }
    assert(reportBytes[7] == 2 && reportBytes[8] == 1 && reportBytes[61] == 2);
    memset(packet, 0, sizeof packet);
    send();
    assert(reportBytes[1] == 2 && reportBytes[2] == 7 && reportBytes[61] == 1);
    send();
    assert(native_touch_hid_reports == 3);
}
