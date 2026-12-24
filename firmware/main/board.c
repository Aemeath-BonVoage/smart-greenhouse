// 板级相关代码，当前适配乐鑫的 QEMU 仿真器
#include "esp_eth.h"
#include "esp_event.h"
#include "esp_netif.h"
#include "esp_private/startup_internal.h"
#include "esp_rom_sys.h"
#include "soc/interrupts.h"
#include "soc/soc.h"
#include "soc/timer_group_reg.h"
#include "board.h"

// 仅 QEMU 需要。实物芯片复位时同时清除中断状态，QEMU 则不会：复位时刻若有中断挂起，对应的 CPU 中断输入将一直处于有效电平，
// 清空中断矩阵也无法撤销。启动过程中首个使用该中断输入的模块会在处理函数注册之前被中断，导致芯片反复崩溃、无法启动。
// 因此在系统启用首个中断输入（定时器，初始化优先级 100）之前，将定时器中断依次映射到每个中断输入并清除，使其恢复无效电平。
// 移植到实物硬件后可以删除，保留也不影响运行
ESP_SYSTEM_INIT_FN(quiet_lines, SECONDARY, BIT(0), 99)
{
    REG_CLR_BIT(TIMG_INT_ENA_TIMERS_REG(0), TIMG_LACT_INT_ENA);
    for (int cpu = 0; cpu < 2; cpu++) {
        for (int line = 0; line < 32; line++) {
            esp_rom_route_intr_matrix(cpu, ETS_TG0_LACT_LEVEL_INTR_SOURCE, line);
            REG_WRITE(TIMG_INT_CLR_TIMERS_REG(0), TIMG_LACT_INT_CLR);
        }
        esp_rom_route_intr_matrix(cpu, ETS_TG0_LACT_LEVEL_INTR_SOURCE, ETS_INVALID_INUM);
    }
    return ESP_OK;
}

void board_net_start(void)                  // QEMU 虚拟网口
{
    const esp_netif_config_t netif_config = ESP_NETIF_DEFAULT_ETH();
    const eth_mac_config_t mac_config = ETH_MAC_DEFAULT_CONFIG();
    eth_phy_config_t phy_config = ETH_PHY_DEFAULT_CONFIG();
    phy_config.autonego_timeout_ms = 100;
    const esp_eth_config_t config = ETH_DEFAULT_CONFIG(esp_eth_mac_new_openeth(&mac_config), esp_eth_phy_new_dp83848(&phy_config));
    esp_eth_handle_t eth;
    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    ESP_ERROR_CHECK(esp_eth_driver_install(&config, &eth));
    ESP_ERROR_CHECK(esp_netif_attach(esp_netif_new(&netif_config), esp_eth_new_netif_glue(eth)));
    ESP_ERROR_CHECK(esp_eth_start(eth));
}
