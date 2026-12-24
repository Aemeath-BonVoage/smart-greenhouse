// 只在电脑上测试时用：一次算好几套互相独立的仿真。先核对、后控制，和固件里的顺序一样
#include <stddef.h>
#include "gh_core.h"
#include "gh_msg.h"

void host_sizes(uint32_t *n)
{
    n[0] = sizeof(gh_sample), n[1] = sizeof(gh_result), n[2] = sizeof(gh_events);
    n[3] = sizeof(gh_ctrl), n[4] = sizeof(gh_check), n[5] = sizeof(gh_fix), n[6] = sizeof(gh_ctrl_saved), n[7] = sizeof(gh_check_saved);
    n[8] = sizeof(gh_minute), n[9] = sizeof(gh_ask);
}

void host_step(int n, gh_ctrl *c, gh_check *k, const gh_sample *s, const gh_result *r, const uint32_t *has, gh_events *e)
{
    for (int i = 0; i < n; i++) {
        gh_fix f;
        gh_check_step(&k[i], &s[i], c[i].u, has[i] ? &r[i] : NULL, true, &e[i]);
        gh_check_fix(&k[i], &f);
        gh_ctrl_step(&c[i], &s[i], &f);
    }
}
