// UFS device well-known LUN only. START STOP UNIT, power condition ACTIVE,
// with no data transfer. The first, passive build does not include this header.
static bool ufs_active(uint8_t lun, const uint8_t *c, size_t n, uint32_t dir,
                       uint32_t dma, uint32_t bytes)
{
    return lun == 0xd0 && !dir && !dma && !bytes && c && n == 6 &&
           c[0] == 0x1b && !c[1] && !c[2] && !c[3] && c[4] == 0x10 && !c[5];
}
