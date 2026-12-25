// 控制算法：加热、风机和 CO2 补给采用“前馈 + PI”，其余设备按规则开关。与 greenhouse/controller.py 一一对应
#include <math.h>
#include <string.h>
#include "gh_core.h"

#define BLIND 30u                           // 传感器失效超过该时长（min）后，跟随最近的有效分区

static float clip(float x, float lo, float hi) { return x < lo ? lo : x > hi ? hi : x; }

bool gh_sane(const gh_reading *r)
{
    return r->T > -30 && r->T < 60 && r->RH > 5 && r->RH < 105 && r->CO2 > 100 && r->CO2 < 6500 && r->soil >= 0 && r->soil <= 100;
}

float gh_hs(float T) { return 10998.0f / (8314.0f * (T + 273.15f)) * expf(17.4f * T / (T + 239.0f)); }

float gh_ppm(float X, float T) { return X * 8.314f * (T + 273.15f) / (0.04401f * 101325.0f) * 1e6f; }

// 带抗积分饱和的 PI，输出 0～1。known：由模型计算的前馈量
static float pi_step(float *I, float Kp, float Ti, float dt, float e, float known)
{
    float u = Kp * e + *I + known;
    if ((u < 1 || e < 0) && (u > 0 || e > 0))              // 输出饱和时停止向同一方向积分
        *I = clip(*I + dt * Kp / Ti * e, -1, 1);
    return clip(u, 0, 1);
}

// 带回差的开关控制
static bool hold(bool on, bool start, bool stop) { return (on || start) && !stop; }

// 按作物收益与补气成本计算 CO2 设定值，ppm：光照越强越高，通风越大越低
static float best_co2(float T, float air, float light)
{
    float k = fmaxf(1e-4f, (-5.11e-6f * T + 2.3e-4f) * T - 6.29e-4f);
    float X = GH_GAM + GH_PHO * light / k * (sqrtf(k * (GH_WORTH - 1) / air) - 1);
    return clip(gh_ppm(X, T), 400, 1000);
}

const char *gh_plan_wrong(const gh_slot *p, uint32_t n)
{
    if (n < 1 || n > GH_PLAN) return "设定计划须为 1～6 个时段";
    for (uint32_t i = 0; i < n; i++) {
        if (p[i].from >= GH_DAY || (i && p[i].from <= p[i - 1].from)) return "时段须按时间升序且不重复";
        if (!(p[i].T >= 10 && p[i].T <= 25)) return "温度设定须在 10～25 ℃ 之间";
        if (!(p[i].RH >= 60 && p[i].RH <= 90)) return "湿度设定须在 60～90 % 之间";
    }
    return NULL;
}

void gh_plan_use(gh_ctrl *c, uint32_t t)
{
    uint32_t k = c->slots - 1;
    for (uint32_t i = 0; i < c->slots; i++)
        if (c->plan[i].from <= t % GH_DAY) k = i;
    c->T_set = c->plan[k].T;
    c->RH_set = c->plan[k].RH;
}

// 安全保护：过热或过冷时，下列设备无论自动或手动均强制执行表中开度，负数表示不干预。自动控制在 33 ℃ 以上时的输出与此一致
static const float SAFE[2][GH_D] = {
    //  加热 风机 侧窗 CO2 遮阳 喷雾 补光 滴灌
    {0, 1, 1, -1, -1, -1, 0, -1},           // 过热
    {1, 0, 0, -1, -1, -1, -1, -1},          // 过冷
};

// 触发与解除之间设 2 ℃ 回差，避免频繁切换
static int32_t guard(int32_t now, float T)
{
    if (T > 35 || (now > 0 && T > 33)) return 1;
    if (T < 5 || (now < 0 && T < 7)) return -1;
    return 0;
}

void gh_ctrl_init(gh_ctrl *c)
{
    memset(c, 0, sizeof *c);
    c->plan[0] = (gh_slot){0, 16.1f, 84.0f};
    c->slots = 1;
    gh_plan_use(c, 0);
    for (int z = 0; z < GH_Z; z++)
        for (int d = 0; d < GH_D; d++) c->manual[z][d] = -1;
}

// 处理无有效读数但设备仍可控的分区：手动设备按手动值执行；自动设备先保持原开度，30 分钟后跟随最近的有效分区，避免开度长期不变
static void follow(gh_ctrl *c, const gh_sample *s, uint32_t gap)
{
    for (int z = 0; z < GH_Z; z++) {
        int near = -1;
        c->blind[z] = s->ok >> z & 1 ? 0 : c->blind[z] + gap;
        if (!c->blind[z] || !(s->heard >> z & 1)) continue;
        for (int n = 0; n < GH_Z; n++)
            if ((s->ok >> n & 1) && (near < 0 || (n - z) * (n - z) < (near - z) * (near - z))) near = n;
        for (int d = 0; d < GH_D; d++) {
            if (c->manual[z][d] >= 0) c->u[z][d] = c->manual[z][d];
            else if (near >= 0 && c->blind[z] > BLIND && c->manual[near][d] < 0) c->u[z][d] = c->u[near][d];
        }
    }
}

void gh_ctrl_step(gh_ctrl *c, const gh_sample *s, const gh_fix *f)
{
    uint32_t gap = c->started ? s->t - c->t : 1;           // 距上次计算的分钟数，正常为 1，缺失时按实际间隔计，上限 10
    if (gap == 0) return;
    if (gap > 10) gap = 10;
    if (s->t / GH_DAY != c->t / GH_DAY) memset(c->light, 0, sizeof c->light);   // 跨日时累计光照清零
    c->t = s->t;
    c->started = 1;
    gh_plan_use(c, s->t);
    for (int z = 0; z < GH_Z; z++)                         // 手动时限到期后恢复自动控制；剩余时间超过一天表明时间已回退，同样恢复
        for (int d = 0; d < GH_D; d++)
            if (c->until[z][d] && c->until[z][d] - s->t - 1 >= GH_DAY) c->manual[z][d] = -1, c->until[z][d] = 0;

    const float dt = GH_DT * (float)gap, G = s->G, To = s->To, Ho = s->RHo / 100 * gh_hs(To);
    const uint32_t m = s->t % GH_DAY;                      // 当日第几分钟
    for (int z = 0; z < GH_Z; z++) {
        float *u = c->u[z], *I = c->I[z];
        const float sun = G * (1 - GH_SHADE * u[GH_U_SHADE]);
        const float light = sun + GH_LAMP / GH_PAR * u[GH_U_LAMP];               // 补光折算为等效室外日照
        c->light[z] += GH_PAR * light * dt * 1e-6f;        // 由室外日照与设备开度计算，不依赖该分区的读数
        if (!(s->ok >> z & 1)) continue;                   // 该分区无有效读数，由 follow 处理
        const float T = s->zone[z].T, RH = s->zone[z].RH - f->b[z], CO2 = s->zone[z].CO2 - f->bc[z], soil = s->zone[z].soil;
        const float *man = c->manual[z], *safe = SAFE[(c->guard[z] = guard(c->guard[z], T)) < 0];
#define PICK(d, v) (c->guard[z] && safe[d] >= 0 ? safe[d] : man[d] >= 0 ? man[d] : (v))    /* 优先级：安全保护 > 手动 > 自动 */

        const float heat = u[GH_U_HEAT], fan = u[GH_U_FAN];                      // 上一分钟的开度
        u[GH_U_LAMP] = PICK(GH_U_LAMP, hold(u[GH_U_LAMP] > 0.5f, T < 24.5f, T > 25.5f) && m >= 15 * 60 && m < 23 * 60 && c->light[z] < GH_LIGHT_SET);
        u[GH_U_DRIP] = PICK(GH_U_DRIP, hold(u[GH_U_DRIP] > 0.5f, soil < 70, soil > 80));
        u[GH_U_SHADE] = PICK(GH_U_SHADE, hold(u[GH_U_SHADE] > 0.5f, T > 32 && G > 300, T < 29 || G < 150));
        u[GH_U_MIST] = PICK(GH_U_MIST, hold(u[GH_U_MIST] > 0.5f, (T > 30 && RH < 75) || RH < 50, RH > 85 || (T < 28 && RH > 55)));
        u[GH_U_WINDOW] = PICK(GH_U_WINDOW, clip((T - 28) / 2, 0, 1));

        // 湿度回路：由模型计算所需通风量作为前馈，PI 补偿剩余误差；温度过高时同样开启风机。
        // 降温时饱和水汽浓度下降，前馈据此提前增大风机开度，例如补光灯关闭后
        const float leak = GH_F_LEAK[z] * GH_LEAK, window = GH_WINDOW * u[GH_U_WINDOW];
        const float base = GH_CAO * GH_F_U[z] + GH_CQV * (window + leak - GH_LEAK);           // 风机关闭时的散热系数，W/(m²·K)
        const float free = GH_CRAD * sun + GH_LAMP_W * u[GH_U_LAMP];                          // 日照与补光提供的热量，W/m²
        const float dT = (GH_HEAT * heat + free - (base + GH_CQV * GH_FAN * fan) * (T - To)) / GH_CQ;
        const float sat = gh_hs(T), H_set = c->RH_set / 100 * sat;
        const float rise = 17.4f * 239 / ((T + 239) * (T + 239)) - 1 / (T + 273.15f);         // 温度每升高 1 ℃，饱和水汽浓度的相对增量
        const float need_v = (GH_CEV * GH_F_EV[z] * (sat - H_set) - GH_CH * H_set * rise * dT) / fmaxf(H_set - Ho, 3e-4f) - leak;
        const float ev = RH - c->RH_set, ffv = clip(need_v / GH_FAN, 0, 1);
        if (man[GH_U_FAN] >= 0) {
            u[GH_U_FAN] = PICK(GH_U_FAN, 0);
            I[1] = clip(u[GH_U_FAN] - GH_KP_RH * ev - ffv, -1, 1);              // 积分项跟踪手动值，实现无扰切换
        } else {
            const float v = pi_step(&I[1], GH_KP_RH, GH_TI_RH, dt, ev, ffv);
            u[GH_U_FAN] = PICK(GH_U_FAN, fmaxf(clip((T - 27) / 2, 0, 1), v));
        }

        // 温度回路：前馈计入通风散热、补光灯发热和日照得热
        const float air = GH_FAN * u[GH_U_FAN] + window + leak;
        const float eq = c->T_set - T, ffq = ((base + GH_CQV * GH_FAN * u[GH_U_FAN]) * (c->T_set - To) - free) / GH_HEAT;
        if (man[GH_U_HEAT] >= 0) {
            u[GH_U_HEAT] = PICK(GH_U_HEAT, 0);
            I[0] = clip(u[GH_U_HEAT] - GH_KP_T * eq - ffq, -1, 1);
        } else {
            const float v = pi_step(&I[0], GH_KP_T, GH_TI_T, dt, eq, ffq);
            u[GH_U_HEAT] = PICK(GH_U_HEAT, v);
        }

        // CO2 回路：等效日照不高于 40 W/m² 时停止补给
        const float gas = pi_step(&I[2], GH_KP_C, GH_TI_C, dt, best_co2(T, air, light) - CO2, 0);
        u[GH_U_CO2] = PICK(GH_U_CO2, light > 40 ? gas : 0);
#undef PICK
    }
    follow(c, s, gap);
}

// 无响应的分区和由安全保护接管的设备除外；恢复自动的设备保持当前开度，由下一次计算更新
void gh_ctrl_manual(gh_ctrl *c, uint32_t heard)
{
    for (int z = 0; z < GH_Z; z++)
        for (int d = 0; d < GH_D; d++)
            if ((heard >> z & 1) && c->manual[z][d] >= 0 && !(c->guard[z] && SAFE[c->guard[z] < 0][d] >= 0)) c->u[z][d] = c->manual[z][d];
}

#define COPY(x) memcpy(to->x, from->x, sizeof to->x)

void gh_ctrl_save(const gh_ctrl *from, gh_ctrl_saved *to)
{
    to->version = GH_SAVED_VERSION;
    to->t = from->t;
    to->slots = from->slots;
    COPY(plan), COPY(until), COPY(light), COPY(manual), COPY(I);
}

bool gh_ctrl_load(gh_ctrl *to, const gh_ctrl_saved *from)
{
    if (from->version != GH_SAVED_VERSION || gh_plan_wrong(from->plan, from->slots)) return false;
    for (const float *f = from->light; f < (const float *)(from + 1); f++)   // light 至末尾均为 float，存在非有限值时整体弃用
        if (!isfinite(*f)) return false;
    gh_ctrl_init(to);
    to->t = from->t;
    to->slots = from->slots;
    COPY(plan), COPY(until), COPY(light), COPY(manual), COPY(I);
    gh_plan_use(to, to->t);
    return true;
}
