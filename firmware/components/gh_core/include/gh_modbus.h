// Modbus-RTU 主站的组帧与解析。仅处理字节数据，不涉及串口，可在电脑端测试
#pragma once
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

enum { MB_READ_HOLDING = 0x03, MB_READ_INPUT = 0x04, MB_WRITE_MULTI = 0x10 };

// 解析结果：0 为正常；1～11 为从站返回的异常码；负数为无效帧
enum { MB_OK = 0, MB_SHORT = -1, MB_CRC = -2, MB_WRONG = -3 };

#define MB_MAX_REGS 16
#define MB_MAX_FRAME (9 + 2 * MB_MAX_REGS)

uint16_t mb_crc16(const uint8_t *p, size_t n);

// 生成请求帧，返回帧长
size_t mb_read(uint8_t *f, uint8_t addr, uint8_t fc, uint16_t reg, uint16_t n);
size_t mb_write(uint8_t *f, uint8_t addr, uint16_t reg, uint16_t n, const uint16_t *v);

// 正常响应的帧长
size_t mb_read_len(uint16_t n);
#define MB_WRITE_LEN 8
#define MB_ERROR_LEN 5

// 解析响应帧
int mb_parse_read(const uint8_t *f, size_t len, uint8_t addr, uint8_t fc, uint16_t n, uint16_t *v);
int mb_parse_write(const uint8_t *f, size_t len, uint8_t addr, uint16_t reg, uint16_t n);

#ifdef __cplusplus
}
#endif
