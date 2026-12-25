// 总线任务，优先级最高：经 Modbus-RTU 读取 5 个从站，并将计算所得的开度写入 4 个分区
#include <math.h>
#include <stdatomic.h>
#include "driver/gpio.h"
#include "driver/uart.h"
#include "esp_log.h"
#include "esp_task_wdt.h"
#include "app.h"
#include "board.h"
#include "gh_modbus.h"

#define PORT UART_NUM_1
#define TRIES 3                             // 单次请求的最大发送次数，无响应时重发
#define LOST 3                              // 连续 3 分钟读取失败，判定为通信中断
#define WEATHER 5                           // 室外气象站的从站地址

static _Atomic uint32_t minute;

uint32_t bus_now(void) { return atomic_load(&minute); }

// 发送请求并接收响应，返回接收字节数。异常响应仅 5 字节，故先接收 5 字节，确认为正常响应后再接收其余部分
static size_t ask(const uint8_t *q, size_t n, uint8_t *r, size_t want)
{
    uart_flush_input(PORT);
    uart_write_bytes(PORT, q, n);
    int got = uart_read_bytes(PORT, r, MB_ERROR_LEN, pdMS_TO_TICKS(200));
    if (got == MB_ERROR_LEN && !(r[1] & 0x80)) {
        const int more = uart_read_bytes(PORT, r + got, want - got, pdMS_TO_TICKS(50));
        if (more > 0) got += more;
    }
    return got > 0 ? got : 0;
}

static bool get(uint8_t addr, uint8_t fc, uint16_t n, uint16_t *v, int tries)
{
    uint8_t q[8], r[MB_MAX_FRAME];
    const size_t len = mb_read(q, addr, fc, 0, n);
    while (tries--) {
        const size_t got = ask(q, len, r, mb_read_len(n));
        if (mb_parse_read(r, got, addr, fc, n, v) == MB_OK) return true;
    }
    return false;
}

static bool set(uint8_t addr, uint16_t n, const uint16_t *v)
{
    uint8_t q[MB_MAX_FRAME], r[MB_WRITE_LEN];
    const size_t len = mb_write(q, addr, 0, n, v);
    for (int i = 0; i < TRIES; i++) {
        const size_t got = ask(q, len, r, sizeof r);
        if (mb_parse_write(r, got, addr, 0, n) == MB_OK) return true;
    }
    return false;
}

// 读取室外气象，返回当前时间，尚未取得时间时返回 0
static uint32_t read_outside(gh_sample *s)
{
#if CONFIG_GH_CLOCK_SNTP                    // 时间取自系统时钟，每分钟读取一次气象站，无响应时沿用上一次的数据
    uint16_t v[3];
    const uint32_t t = clock_minute();
    if (!t || t == s->t || !get(WEATHER, MB_READ_INPUT, 3, v, TRIES)) return t;
#else                                       // 时间取自气象站寄存器，仿真加速或暂停时，控制器随之同步
    uint16_t v[5];
    if (!get(WEATHER, MB_READ_INPUT, 5, v, TRIES)) return 0;
    const uint32_t t = (uint32_t)v[3] << 16 | v[4];
#endif
    s->To = (int16_t)v[0] / 100.0f;
    s->RHo = v[1] / 100.0f;
    s->G = v[2] / 10.0f;
    return t;
}

// 读取一个分区，读数有效时返回 true。fresh：启动后首次读取或通信恢复，此时设备开度未知，需一并读取
static bool read_zone(reading *now, int z, int tries, bool fresh)
{
    uint16_t v[GH_D];
    if (!get(z + 1, MB_READ_INPUT, 4, v, tries)) return false;
    now->s.heard |= 1u << z;
    const gh_reading r = {(int16_t)v[0] / 100.0f, v[1] / 100.0f, v[2] / 10.0f, v[3] / 100.0f};
    if (fresh && get(z + 1, MB_READ_HOLDING, GH_D, v, TRIES))
        for (int d = 0; d < GH_D; d++) now->u[z][d] = v[d] / 10000.0f;
    if (!gh_sane(&r)) return false;         // 读数超出量程（传感器故障）：丢弃，保留上一次的值
    now->s.zone[z] = r;
    return true;
}

static void write_zone(reading *now, int z, const float u[GH_D])
{
    uint16_t v[GH_D];
    for (int d = 0; d < GH_D; d++) v[d] = (uint16_t)lroundf(u[d] * 10000);
    if (!set(z + 1, GH_D, v)) {
        ESP_LOGW("bus", "%d 区开度写入失败", z + 1);
        return;
    }
    for (int d = 0; d < GH_D; d++) now->u[z][d] = v[d] / 10000.0f;
}

static void write_all(reading *now, const output *out)
{
    for (int z = 0; z < GH_Z; z++)
        if (now->s.heard >> z & 1) write_zone(now, z, out->u[z]);   // 无响应的分区不写入，设备保持原开度
}

void bus_task(void *arg)
{
    (void)arg;
    const uart_config_t config = {
        .baud_rate = CONFIG_GH_BUS_BAUD, .data_bits = UART_DATA_8_BITS, .parity = UART_PARITY_DISABLE, .stop_bits = UART_STOP_BITS_1, .source_clk = UART_SCLK_DEFAULT};
    ESP_ERROR_CHECK(uart_driver_install(PORT, 256, 0, 0, NULL, 0));
    ESP_ERROR_CHECK(uart_param_config(PORT, &config));
    ESP_ERROR_CHECK(uart_set_pin(PORT, CONFIG_GH_BUS_TX, CONFIG_GH_BUS_RX, CONFIG_GH_BUS_DE, UART_PIN_NO_CHANGE));
    ESP_ERROR_CHECK(gpio_pullup_en(CONFIG_GH_BUS_RX));                              // 未接线时保持空闲电平，避免悬空引脚引入干扰
    if (CONFIG_GH_BUS_DE >= 0) ESP_ERROR_CHECK(uart_set_mode(PORT, UART_MODE_RS485_HALF_DUPLEX));
    ESP_ERROR_CHECK(esp_task_wdt_add(NULL));

    static reading now = {.s = {.To = 10, .RHo = 70}};              // 气象站始终无响应时采用的室外温度和湿度
    output out;
    bool started = false;
    uint32_t known = 0;                                             // 按位：启动后已读取到数据的分区
    int miss[GH_Z] = {0};
    for (;;) {
        esp_task_wdt_reset();
        const uint32_t t = read_outside(&now.s);
        if (!t || (started && t == now.s.t)) {                      // 尚未取得时间，或尚未进入新的一分钟
            if (started && xQueueReceive(q_output, &out, 0) && out.t == now.s.t) write_all(&now, &out);        // 立即执行手动控制，或补写迟到的计算结果
            vTaskDelay(pdMS_TO_TICKS(20));
            continue;
        }
        now.s.t = t;
        now.s.ok = now.s.heard = now.lost = 0;
        atomic_store(&minute, t);
        for (int z = 0; z < GH_Z; z++) {                            // 通信中断的分区仅尝试一次，避免延误其他分区
            if (read_zone(&now, z, miss[z] < LOST ? TRIES : 1, !started || miss[z])) {
                now.s.ok |= 1u << z;
                miss[z] = 0;
            } else if (miss[z] < LOST) {
                miss[z]++;
            }
            if (miss[z] == LOST) now.lost |= 1u << z;
        }
        started = true;
        known |= now.s.ok;
        now.ready = (known | now.lost) == (1u << GH_Z) - 1;
        xQueueOverwrite(q_check, &now);
        xQueueOverwrite(q_control, &now);

        bool got;
        do got = xQueueReceive(q_output, &out, pdMS_TO_TICKS(1000));
        while (got && out.t != t);                                  // 丢弃上一分钟迟到的结果
        if (!got) ESP_LOGW("bus", "控制计算超时，设备保持原开度");
        else write_all(&now, &out);
    }
}
