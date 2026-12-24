#include "gh_modbus.h"

uint16_t mb_crc16(const uint8_t *p, size_t n)
{
    uint16_t c = 0xFFFF;
    while (n--) {
        c ^= *p++;
        for (int i = 0; i < 8; i++) c = c & 1 ? (c >> 1) ^ 0xA001 : c >> 1;
    }
    return c;
}

static uint8_t *put16(uint8_t *p, uint16_t v)              // 数据字段高字节在前
{
    *p++ = v >> 8;
    *p++ = v & 0xFF;
    return p;
}

static size_t seal(uint8_t *f, uint8_t *p)                 // 附加 CRC，低字节在前
{
    const uint16_t c = mb_crc16(f, p - f);
    *p++ = c & 0xFF;
    *p++ = c >> 8;
    return p - f;
}

size_t mb_read(uint8_t *f, uint8_t addr, uint8_t fc, uint16_t reg, uint16_t n)
{
    uint8_t *p = f;
    *p++ = addr;
    *p++ = fc;
    p = put16(put16(p, reg), n);
    return seal(f, p);
}

size_t mb_write(uint8_t *f, uint8_t addr, uint16_t reg, uint16_t n, const uint16_t *v)
{
    uint8_t *p = f;
    *p++ = addr;
    *p++ = MB_WRITE_MULTI;
    p = put16(put16(p, reg), n);
    *p++ = (uint8_t)(2 * n);
    for (int i = 0; i < n; i++) p = put16(p, v[i]);
    return seal(f, p);
}

size_t mb_read_len(uint16_t n) { return 5 + 2 * (size_t)n; }

// 依次校验帧长、CRC、地址和功能码；从站返回异常响应时，返回其异常码
static int check(const uint8_t *f, size_t len, uint8_t addr, uint8_t fc, size_t want)
{
    if (len < MB_ERROR_LEN) return MB_SHORT;
    const size_t n = f[1] & 0x80 ? MB_ERROR_LEN : want;
    if (len < n) return MB_SHORT;
    if (mb_crc16(f, n - 2) != (uint16_t)(f[n - 2] | f[n - 1] << 8)) return MB_CRC;
    if (f[0] != addr || (f[1] & 0x7F) != fc) return MB_WRONG;
    return f[1] & 0x80 ? (f[2] ? f[2] : MB_WRONG) : MB_OK;
}

int mb_parse_read(const uint8_t *f, size_t len, uint8_t addr, uint8_t fc, uint16_t n, uint16_t *v)
{
    const int r = check(f, len, addr, fc, mb_read_len(n));
    if (r != MB_OK) return r;
    if (f[2] != 2 * n) return MB_WRONG;
    for (int i = 0; i < n; i++) v[i] = (uint16_t)(f[3 + 2 * i] << 8 | f[4 + 2 * i]);
    return MB_OK;
}

int mb_parse_write(const uint8_t *f, size_t len, uint8_t addr, uint16_t reg, uint16_t n)
{
    const int r = check(f, len, addr, MB_WRITE_MULTI, MB_WRITE_LEN);
    if (r != MB_OK) return r;
    return (f[2] << 8 | f[3]) == reg && (f[4] << 8 | f[5]) == n ? MB_OK : MB_WRONG;
}
