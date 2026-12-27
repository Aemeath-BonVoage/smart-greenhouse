// 联合校准：巡检小车的单次现场测量同时校准传感器偏差与温室模型，并由校准后的模型决定派车时机。
// 与 greenhouse/car.py 的 Model、JointCar 一一对应，另增加通信中断、停机和读数达到上限时的处理
#include <math.h>
#include <string.h>
#include "gh_core.h"

#define DOUBT 5                             // 偏差方差超过该值，表示原估计不可信，待小车核实
#define FROZEN 20                           // 偏差方差超过该值，表示读数突变后尚未核实，暂停以模型更新估计
#define RENEWED 10.0f                       // 传感器可能已更换时，偏差方差的取值
#define LOST 3u                             // 超过 3 分钟无有效读数，恢复后传感器可能已更换
#define QUIET 45u                           // 启动、突变报警或通信恢复后 45 分钟内，同一分区不再报警，结束时核对残差
#define LOOSE 60u                           // 通信恢复后 60 分钟内再次中断，可能是接触不良
#define REST 30u                            // 可能接触不良时，通信连续正常 30 分钟后再派车
#define TOP 100                             // 湿度读数的上限，%RH。读数处于上限时，与小车测量值之差仅为偏差的下限
#define STUCK 720u                          // 读数处于上限期间，小车测量一次后，间隔 12 小时再次测量
#define WARM 60u                            // 首次启动 60 分钟后开始报警；每次启动 60 分钟后开始更新模型系数
#define FIRST_GO 30u                        // 启动 30 分钟后开始派车，用户请求的校准不受此限
#define TIMEOUT 40u                         // 派车后 40 分钟仍无结果，判定本次任务失败
#define HOLD 15u                            // 任务失败后，间隔 15 分钟再派车

void gh_check_init(gh_check *k)
{
    memset(k, 0, sizeof *k);
    k->goal = -1;
    k->th = GH_TH;
    for (int z = 0; z < GH_Z; z++) {
        k->coef[z][0] = k->coef[z][1] = 1;
        k->P[z] = k->C[z][0][0] = k->var[z] = 4;
        for (int j = 1; j < 4; j++) k->C[z][j][j] = GH_SD * GH_SD;
    }
}

// 将 4 个分区的模型水汽浓度递推一分钟，并同步更新灵敏度。灵敏度忽略经相邻分区耦合的间接影响
static void advance(gh_check *k, const gh_sample *s, const float u[GH_Z][GH_D], float Ho)
{
    float dH[GH_Z];
    for (int z = 0; z < GH_Z; z++) {
        const float H = k->H[z], sat = gh_hs(s->zone[z].T), q = GH_FAN * u[z][GH_U_FAN] + GH_WINDOW * u[z][GH_U_WINDOW];
        const float light = s->G * (1 - GH_SHADE * u[z][GH_U_SHADE]) + GH_LAMP / GH_PAR * u[z][GH_U_LAMP];
        const float phi = light / (light + 150) - 0.3f;        // 蒸腾的光照调制项，随光照增强而增大，已减去日均值
        const float e0 = GH_CEV * GH_F_EV[z], e = (k->coef[z][0] + k->coef[z][2] * phi) * e0, v = k->coef[z][1] * q + GH_F_LEAK[z] * GH_LEAK;
        float w = e + v;                                       // 水汽方程的衰减系数，m/s
        dH[z] = e * (sat - H) + GH_MIST * u[z][GH_U_MIST] - v * (H - Ho);
        for (int n = z - 1; n <= z + 1; n += 2)                // 与相邻分区的换气
            if (n >= 0 && n < GH_Z) dH[z] += GH_MIX_V * (k->H[n] - H), w += GH_MIX_V;
        const float src[3] = {e0 * (sat - H), -q * (H - Ho), e0 * (sat - H) * phi};
        for (int j = 0; j < 3; j++) k->S[z][j] += GH_DT / GH_CH * (src[j] - w * k->S[z][j]);
    }
    for (int z = 0; z < GH_Z; z++) k->H[z] += GH_DT / GH_CH * dH[z];
}

// 扩展卡尔曼滤波的量测更新，同时修正 4 个状态：d = K * 误差，C 减去 K * (C h)'。
// 系数改变后，模型水汽和近期残差按灵敏度同步修正，等效于始终使用新系数
static void correct(gh_check *k, int z, const float Ch[4], float S, float err, float sat)
{
    float dH = 0;
    for (int i = 0; i < 4; i++)
        for (int j = 0; j < 4; j++) k->C[z][i][j] -= Ch[i] / S * Ch[j];
    k->b[z] += Ch[0] / S * err;
    for (int j = 0; j < 3; j++) {
        k->coef[z][j] += Ch[j + 1] / S * err;
        dH += k->S[z][j] * Ch[j + 1] / S * err;
    }
    k->H[z] += dH;
    for (int n = 0; n < GH_N; n++) k->resid[n][z] -= 100 * dH / sat;
}

// 每 15 分钟一次的量测更新：读数 - 模型 = b + 灵敏度 * 系数误差 + 模型误差
static void watch(gh_check *k, int z, float sat)
{
    if (k->C[z][0][0] > FROZEN) return;
    float e = 0, known = 0, Ch[4], S = 0, h[4] = {1};
    int n = 0;
    for (int j = 0; j < GH_N; j++)
        if (k->good[z] >> j & 1) e += k->resid[j][z], n++;
    if (n < 12) return;                     // 15 分钟内有效读数不足 12 个
    e = e / n - k->b[z];
    for (int j = 0; j < 3; j++) h[j + 1] = 100 * k->S[z][j] / sat;
    for (int i = 0; i < 4; i++) {
        Ch[i] = 0;
        for (int j = 0; j < 4; j++) {
            Ch[i] += k->C[z][i][j] * h[j];
            if (i && j) known += h[i] * k->C[z][i][j] * h[j];  // 系数不确定性引起的残差方差
        }
        S += h[i] * Ch[i];
    }
    const float d = e - k->mean[z];
    k->mean[z] += d / 96;
    k->var[z] += (d * d - known - k->var[z]) / 96;
    correct(k, z, Ch, S + fmaxf(GH_RM, 96 * k->var[z]), e, sat);
}

// 传感器可能已更换，原估计仅供参考，以下一次现场测量为准。此前开始的测量不再适用，重新派车
static void renew(gh_check *k, int z)
{
    k->C[z][0][0] = fmaxf(k->C[z][0][0], RENEWED);
    k->P[z] = fmaxf(k->P[z], RENEWED);
    if (k->goal == z) k->goal = -1;
}

// 现场测量后的量测更新：以固定传感器同一时段的平均值减去小车测量值，作为偏差的观测值
static bool learn(gh_check *k, const gh_sample *s, const gh_result *r, gh_events *e)
{
    const int z = (int)r->zone;
    float y = 0, c = 0;
    int n = 0;
    bool top = false;
    if (r->zone >= GH_Z || r->to < r->from || r->to - r->from >= GH_HIST) return false;
    for (uint32_t t = r->from; t <= r->to; t++) {
        const uint32_t j = t % GH_HIST;
        if (k->ht[j] == t + 1 && (k->hok[j] >> z & 1)) y += k->hy[j][z], c += k->hc[j][z], n++, top |= k->hy[j][z] == TOP;
    }
    if (n == 0) return false;               // 对应时段的读数已不在缓存中，无法比较
    e->rh = y / n - r->RH;
    if (top) {
        const bool stuck = k->top[z] && k->age - k->top[z] >= STUCK;        // 读数长时间处于上限，传感器很可能已失效
        k->top[z] = k->age;
        if (e->rh < k->b[z] && !stuck) return false;                        // 下限小于原估计，不提供新的信息
    }
    e->checked = z;
    e->co2 = c / n - r->CO2;
    e->before = k->b[z];
    const float err = e->rh - k->b[z];
    if (err * err > GH_GATE * GH_GATE * (k->C[z][0][0] + GH_R)) renew(k, z);      // 与原估计之差超过标准差的 GH_GATE 倍，传感器状态已改变
    float Ch[4];
    for (int i = 0; i < 4; i++) Ch[i] = k->C[z][i][0];
    correct(k, z, Ch, Ch[0] + GH_R, err, gh_hs(s->zone[z].T));
    const float g = k->P[z] / (k->P[z] + GH_R);
    k->bc[z] += g * (e->co2 - k->bc[z]);
    k->P[z] *= 1 - g;
    k->asked &= ~(1u << z);
    e->after = k->b[z];
    // 记录测量时段内残差与偏差估计之差，即模型误差与湿度的实际变化，用于核对此后的残差
    float d = 0;
    n = 0;
    for (uint32_t t = r->from; t <= r->to; t++) {
        const uint32_t ago = s->t - t, m = (k->age + GH_N - ago) % GH_N;
        if (ago < GH_N && (k->good[z] >> m & 1)) d += k->resid[m][z], n++;
    }
    // 模型重新起算后 QUIET 分钟内，该差值主要是起算误差，不予记录
    k->dev[z] = n && k->age - k->born[z] > QUIET ? d / n - k->b[z] : 0;
    return true;
}

// 选择目标分区：待核实的分区优先，其次为用户请求的分区，再次为方差超过阈值的分区；后两类取距离最近者。
// ok 按位表示可派车的分区
static int pick(const gh_check *k, uint32_t ok)
{
    int best = -1;
    float far = 1e9f, most = DOUBT;
    for (int z = 0; z < GH_Z; z++)
        if ((ok >> z & 1) && k->C[z][0][0] > most) most = k->C[z][0][0], best = z;
    if (best >= 0) return best;
    for (int pass = 0; pass < 2 && best < 0; pass++)
        for (int z = 0; z < GH_Z; z++) {
            const bool want = (ok >> z & 1) && (pass == 0 ? (k->asked >> z & 1) : k->C[z][0][0] > k->th);
            const float d = fabsf(GH_ZONE_X[z] - k->x);
            if (want && d < far) far = d, best = z;
        }
    return best;
}

static void dispatch(gh_check *k, uint32_t t, uint32_t ok, bool car_ok, gh_events *e)
{
    if (k->goal >= 0 && t - k->goal_t > TIMEOUT) {
        e->late = k->goal;
        k->goal = -1;
        k->hold_t = t + HOLD;
    }
    if ((k->age <= FIRST_GO && !k->asked) || k->goal >= 0 || !car_ok || t < k->hold_t) return;
    const int z = pick(k, ok);
    if (z >= 0) {
        k->goal = z;
        k->goal_t = k->goal_id = t;         // 每分钟最多派车一次，以时间作为任务编号可保证唯一
        k->x = GH_ZONE_X[z];
        e->go = z;
    } else if (k->x > 0) {                  // 无任务时返回充电点
        k->x = 0;
        e->go = -2;
    }
}

// 时间更新：n 分钟未测量，估计的方差相应增大
static void fade(gh_check *k, int z, float n)
{
    k->P[z] += GH_Q * n;
    k->C[z][0][0] += GH_Q * n;
    for (int j = 1; j < 4; j++) k->C[z][j][j] += GH_QA * n;
}

// 以校正后的读数重新初始化模型水汽浓度
static void restart(gh_check *k, int z, const gh_sample *s)
{
    const bool ok = s->ok >> z & 1;
    k->H[z] = ok ? (s->zone[z].RH - k->b[z]) / 100 * gh_hs(s->zone[z].T) : 0.8f * gh_hs(17);
    memset(k->S[z], 0, sizeof k->S[z]);
}

void gh_check_step(gh_check *k, const gh_sample *s, const float u[GH_Z][GH_D], const gh_result *res, bool car_ok, gh_events *e)
{
    memset(e, 0, sizeof *e);
    e->go = e->checked = e->late = -1;
    if (s->t < k->t) gh_check_init(k);      // 时间回退表明仿真已重新启动，原有估计全部失效
    const float Ho = s->RHo / 100 * gh_hs(s->To);
    uint32_t gap = s->t - k->t;
    if (k->started && gap == 0) return;
    if (!k->started || gap > 60) {          // 首次运行，或时间间断超过 60 分钟：以当前读数重新初始化模型
        const float off = k->t && s->t > k->t ? (float)(gap < 2880 ? gap : 2880) : 0;          // 距上次保存的时长，min，上限 2 天
        const bool away = k->started || (k->alive && (int32_t)(s->t - k->alive) > (int32_t)LOST);      // 总线中断，或停机超过 3 分钟
        const bool fresh = !k->started && !k->alive;                                                   // 首次启动，偏差和模型系数均未知
        for (int z = 0; z < GH_Z; z++) {
            if (away) renew(k, z);
            if (k->started || k->H[z] <= 0) restart(k, z, s);
            k->good[z] = k->rest[z] = k->top[z] = 0;
            k->quiet[z] = fresh ? WARM : QUIET;
            k->born[z] = fresh ? 0 - QUIET - 1 : 0;         // 首次启动时视为早已起算，校准时的差值用作日常水平
            k->dev[z] = 0;
            fade(k, z, off);                // 停机期间传感器仍在漂移
        }
        k->age = 0;
        gap = 0;
        k->started = 1;
    }
    k->t = s->t;

    bool due = false;
    for (uint32_t n = 0; n < gap; n++) {
        k->age++;
        if (k->age % GH_N == GH_N - 1) due = true;
        advance(k, s, u, Ho);
        for (int z = 0; z < GH_Z; z++) {
            k->good[z] &= ~(1u << k->age % GH_N);
            if (n) fade(k, z, 1);           // 计入缺失的分钟
        }
    }

    const uint32_t i = k->age, j = s->t % GH_HIST;
    uint32_t recent = 0;                    // 此前 3 分钟在窗口中的位置
    for (uint32_t n = 1; n <= LOST; n++) recent |= 1u << (i + GH_N - n) % GH_N;
    k->ht[j] = s->t + 1;                    // 保存 t + 1，以 0 表示无数据
    k->hok[j] = s->ok;
    uint32_t moved = 0;                     // 按位：残差与原估计明显不符的分区
    for (int z = 0; z < GH_Z; z++) {
        const float sat = gh_hs(s->zone[z].T);
        k->hy[j][z] = s->zone[z].RH;
        k->hc[j][z] = s->zone[z].CO2;
        if (s->ok >> z & 1) {
            if (i > 0 && k->good[z] == 0) {         // 通信中断 15 分钟以上后恢复，或开机后首次取得读数
                restart(k, z, s);
                if (i >= LOST || k->quiet[z] != WARM) k->born[z] = i;           // 首次启动不足 3 分钟时，仍视为早已起算
            }
            if (i >= LOST && !(k->good[z] & recent)) {              // 连续 3 分钟以上无有效读数后恢复，派车核实。传感器可能晚于控制器就绪，因此开机不足 3 分钟时不判定
                renew(k, z);
                k->quiet[z] = i + QUIET;
                k->rest[z] = k->rest[z] && i < k->rest[z] + LOOSE ? i + REST : i;
            }
            k->resid[i % GH_N][z] = s->zone[z].RH - 100 * k->H[z] / sat;
            k->good[z] |= 1u << i % GH_N;
        }
        // 比较最近 5 分钟与此前 10 分钟的残差均值，发生突变时报警。最近 5 分钟须完整，此前 10 分钟至少 5 分钟有效
        float now = 0, before = 0;
        int full = 0, part = 0;
        bool top = false;
        for (uint32_t n = 0; n < GH_N; n++) {
            const uint32_t m = (i + GH_N - n) % GH_N;
            if (!(k->good[z] >> m & 1)) continue;
            top |= k->hy[(s->t - n) % GH_HIST][z] == TOP;
            if (n < 5) now += k->resid[m][z], full++;
            else before += k->resid[m][z], part++;
        }
        // 传感器未改变时，残差与偏差估计之差 d 接近日常水平。洒水使 d 升高，在抑制期内即可消退；
        // 开门使 d 降低，可能持续较久，现场校准时已降低的不视为传感器改变；读数受上限限制时 d 同样偏低。
        // 首次启动时日常水平未知，以校准时的水平代替
        const float d = now / 5 - k->b[z], first = k->quiet[z] == WARM ? k->dev[z] : 0;
        const float low = fminf(fminf(k->mean[z], first), 0) - GH_LIMIT, high = fmaxf(fmaxf(k->mean[z], first), 0) + GH_LIMIT;
        if (full == 5 && (d > high || (d < low && k->dev[z] >= low && !top))) moved |= 1u << z;
        if (full == 5 && k->quiet[z] && i > k->quiet[z]) {          // 抑制期结束，核对其间传感器是否再次突变
            k->quiet[z] = 0;
            if ((moved >> z & 1) && k->C[z][0][0] <= DOUBT && !k->top[z]) renew(k, z);
        }
        if (i >= GH_N - 1 && full == 5 && part >= 5) {
            e->jump[z] = now / 5 - before / (float)part;
            const float size = fabsf(e->jump[z]), limit = fmaxf(GH_LIMIT, GH_TIMES * sqrtf(k->usual[z])), x = fminf(size, limit);
            if (size > limit && i > k->quiet[z]) {
                e->doubt |= 1u << z;
                k->quiet[z] = i + QUIET;
                k->C[z][0][0] += 25;
                if (k->goal == z) k->goal = -1;                     // 突变前开始的测量不再适用，重新派车
            }
            if (k->seen[z] < GH_DAY) k->seen[z]++;
            k->usual[z] += (x * x - k->usual[z]) / (float)k->seen[z];
        }
        if (k->top[z] && k->good[z] && !top) renew(k, z), k->top[z] = 0;     // 读数离开上限已有 15 分钟，重新校准
        fade(k, z, 1);
        if (due && i > WARM && (s->ok >> z & 1) && s->zone[z].RH != TOP) watch(k, z, sat);
    }

    if (res && k->goal >= 0 && res->id == k->goal_id) {
        learn(k, s, res, e);
        k->goal = -1;
    }
    uint32_t ok = s->ok;                    // 可派车的分区
    for (int z = 0; z < GH_Z; z++) {
        if (k->top[z] && i - k->top[z] < STUCK) ok &= ~(1u << z);
        if (i < k->rest[z] && !((k->asked | moved) >> z & 1)) ok &= ~(1u << z);             // 用户请求校准或传感器已改变时，不受此限
    }
    dispatch(k, s->t, ok, car_ok, e);
}

void gh_check_fix(const gh_check *k, gh_fix *f)
{
    f->t = k->t;
    f->doubt = 0;
    memcpy(f->b, k->b, sizeof f->b);
    memcpy(f->bc, k->bc, sizeof f->bc);
    for (int z = 0; z < GH_Z; z++) {
        f->sd[z] = sqrtf(k->C[z][0][0]);
        f->doubt |= (k->C[z][0][0] > DOUBT) << z;
    }
}

#define COPY(x) memcpy(to->x, from->x, sizeof to->x)

void gh_check_save(const gh_check *from, gh_check_saved *to)
{
    to->version = GH_SAVED_VERSION;
    to->t = from->t;
    COPY(seen), COPY(b), COPY(bc), COPY(coef), COPY(P), COPY(C), COPY(mean), COPY(var), COPY(usual);
}

bool gh_check_load(gh_check *to, const gh_check_saved *from)
{
    if (from->version != GH_SAVED_VERSION) return false;
    for (const float *f = from->b; f < (const float *)(from + 1); f++)       // b 至末尾均为 float，存在非有限值时整体弃用
        if (!isfinite(*f)) return false;
    gh_check_init(to);
    to->t = to->alive = from->t;
    to->x = 1;                              // 重启前的任务已丢失，小车可能停在途中：无校准任务时令其返回充电点
    COPY(seen), COPY(b), COPY(bc), COPY(coef), COPY(P), COPY(C), COPY(mean), COPY(var), COPY(usual);
    return true;
}
