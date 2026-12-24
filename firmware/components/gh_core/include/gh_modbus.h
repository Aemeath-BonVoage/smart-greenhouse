// Modbus-RTU 主站的封帧和解析。只管字节，不管串口，所以在电脑上也能测
#pragma once
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

enum { MB_READ_HOLDING = 0x03, MB_READ_INPUT = 0x04, MB_WRITE_MULTI = 0x10 };

// 解析结果：0 正常；1～11 是从站回的异常码；负数是没法用的帧
enum { MB_OK = 0, MB_SHORT = -1, MB_CRC = -2, MB_WRONG = -3 };

#define MB_MAX_REGS 16
#define MB_MAX_FRAME (9 + 2 * MB_MAX_REGS)

uint16_t mb_crc16(const uint8_t *p, size_t n);

// 封请求帧，返回长度
size_t mb_read(uint8_t *f, uint8_t addr, uint8_t fc, uint16_t reg, uint16_t n);
size_t mb_write(uint8_t *f, uint8_t addr, uint16_t reg, uint16_t n, const uint16_t *v);

// 正常回应有多长
size_t mb_read_len(uint16_t n);
#define MB_WRITE_LEN 8
#define MB_ERROR_LEN 5

// 解析回应
int mb_parse_read(const uint8_t *f, size_t len, uint8_t addr, uint8_t fc, uint16_t n, uint16_t *v);
int mb_parse_write(const uint8_t *f, size_t len, uint8_t addr, uint16_t reg, uint16_t n);

#ifdef __cplusplus
}
#endif
