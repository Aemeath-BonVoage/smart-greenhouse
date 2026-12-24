// 联合校准：巡检小车的单次现场测量同时校准传感器偏差与温室模型，并由校准后的模型决定派车时机。
// 与 greenhouse/car.py 的 Model、JointCar 一一对应
#include <math.h>
#include <string.h>
#include "gh_core.h"

#define ALL ((1u << GH_N) - 1)
#define DOUBT 20                            // 偏差方差超过该值，表示已报警、待小车核实
#define WARM 60u                            // 启动 60 分钟后开始报警和更新模型系数
#define FIRST_GO 30u                        // 启动 30 分钟后开始派车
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
    if (k->C[z][0][0] > DOUBT) return;      // 已报警、待核实的分区暂不更新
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

// 现场测量后的量测更新：以固定传感器同一时段的平均值减去小车测量值，作为偏差的观测值
static bool learn(gh_check *k, const gh_sample *s, const gh_result *r, gh_events *e)
{
    const int z = (int)r->zone;
    float y = 0, c = 0;
    int n = 0;
    if (r->zone >= GH_Z || r->to < r->from || r->to - r->from >= GH_HIST) return false;
    for (uint32_t t = r->from; t <= r->to; t++) {
        const uint32_t j = t % GH_HIST;
        if (k->ht[j] == t + 1 && (k->hok[j] >> z & 1)) y += k->hy[j][z], c += k->hc[j][z], n++;
    }
    if (n == 0) return false;               // 对应时段的读数已不在缓存中，无法比较
    e->checked = z;
    e->rh = y / n - r->RH;
    e->co2 = c / n - r->CO2;
    e->before = k->b[z];
    float Ch[4];
    for (int i = 0; i < 4; i++) Ch[i] = k->C[z][i][0];
    correct(k, z, Ch, Ch[0] + GH_R, e->rh - k->b[z], gh_hs(s->zone[z].T));
    const float g = k->P[z] / (k->P[z] + GH_R);
    k->bc[z] += g * (e->co2 - k->bc[z]);
    k->P[z] *= 1 - g;
    k->asked &= ~(1u << z);
    e->after = k->b[z];
    return true;
}

// 选择目标分区：报警分区优先，其次为用户请求的分区，再次为方差超过阈值的分区；后两类取距离最近者
static int pick(const gh_check *k)
{
    int best = -1;
    float far = 1e9f, most = 5;
    for (int z = 0; z < GH_Z; z++)
        if (k->C[z][0][0] > most) most = k->C[z][0][0], best = z;
    if (best >= 0) return best;
    for (int pass = 0; pass < 2 && best < 0; pass++)
        for (int z = 0; z < GH_Z; z++) {
            const bool want = pass == 0 ? (k->asked >> z & 1) : k->C[z][0][0] > k->th;
            const float d = fabsf(GH_ZONE_X[z] - k->x);
            if (want && d < far) far = d, best = z;
        }
    return best;
}

static void dispatch(gh_check *k, uint32_t t, bool car_ok, gh_events *e)
{
    if (k->goal >= 0 && t - k->goal_t > TIMEOUT) {
        e->late = k->goal;
        k->goal = -1;
        k->hold_t = t + HOLD;
    }
    if (k->age <= FIRST_GO || k->goal >= 0 || !car_ok || t < k->hold_t) return;
    const int z = pick(k);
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
        const float off = k->t && s->t > k->t ? (float)(gap < 2880 ? gap : 2880) : 0;          // 停机时长，min，上限 2 天
        for (int z = 0; z < GH_Z; z++) {
            if (k->started || k->H[z] <= 0) restart(k, z, s);
            k->good[z] = k->quiet[z] = 0;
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
    k->ht[j] = s->t + 1;                    // 保存 t + 1，以 0 表示无数据
    k->hok[j] = s->ok;
    for (int z = 0; z < GH_Z; z++) {
        const float sat = gh_hs(s->zone[z].T);
        k->hy[j][z] = s->zone[z].RH;
        k->hc[j][z] = s->zone[z].CO2;
        if (s->ok >> z & 1) {
            if (i > 0 && k->good[z] == 0) restart(k, z, s);         // 通信中断 15 分钟以上后恢复
            k->resid[i % GH_N][z] = s->zone[z].RH - 100 * k->H[z] / sat;
            k->good[z] |= 1u << i % GH_N;
        }
        // 比较最近 5 分钟与此前 10 分钟的残差均值，发生突变时报警
        if (k->good[z] == ALL) {
            float now = 0, before = 0;
            for (uint32_t n = 0; n < 5; n++) now += k->resid[(i + GH_N - n) % GH_N][z];
            for (uint32_t n = 5; n < GH_N; n++) before += k->resid[(i + GH_N - n) % GH_N][z];
            e->jump[z] = now / 5 - before / 10;
            const float size = fabsf(e->jump[z]), limit = fmaxf(GH_LIMIT, GH_TIMES * sqrtf(k->usual[z])), x = fminf(size, limit);
            if (size > limit && i > k->quiet[z] && i > WARM) {
                e->doubt |= 1u << z;
                k->quiet[z] = i + 45;
                k->C[z][0][0] += 25;
            }
            if (k->seen[z] < GH_DAY) k->seen[z]++;
            k->usual[z] += (x * x - k->usual[z]) / (float)k->seen[z];
        }
        fade(k, z, 1);
        if (due && i > WARM && (s->ok >> z & 1)) watch(k, z, sat);
    }

    if (res && k->goal >= 0 && res->id == k->goal_id) {
        learn(k, s, res, e);
        k->goal = -1;
    }
    dispatch(k, s->t, car_ok, e);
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
    to->t = from->t;
    COPY(seen), COPY(b), COPY(bc), COPY(coef), COPY(P), COPY(C), COPY(mean), COPY(var), COPY(usual);
    return true;
}
