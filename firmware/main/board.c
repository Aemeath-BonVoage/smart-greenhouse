// 板子不一样的地方。现在是乐鑫的 QEMU 仿真器
#include "esp_eth.h"
#include "esp_event.h"
#include "esp_netif.h"
#include "esp_private/startup_internal.h"
#include "esp_rom_sys.h"
#include "soc/interrupts.h"
#include "soc/soc.h"
#include "soc/timer_group_reg.h"
#include "board.h"

// 只有 QEMU 才要这一段。真芯片重启时会把中断一起复位，QEMU 不会：重启那一刻要是正好有个中断挂着，它对应的 CPU 中断线就一直是响着的，
// 中断矩阵清空了也没用。开机时谁先用到这根线，谁就在处理函数还没装上时被打断，芯片反复崩溃，再也起不来。
// 所以赶在系统用第一根线（定时器，优先级 100）之前，把定时器的中断依次接到每根线上，每次都让它变成“没有中断”，线就放下来了。
// 换成真芯片后可以整段删掉，留着也没有影响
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

void board_net_start(void)                  // QEMU 的虚拟网口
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
