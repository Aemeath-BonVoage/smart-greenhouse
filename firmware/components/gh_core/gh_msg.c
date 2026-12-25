#include "gh_msg.h"
#include <math.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static const char *const DEVICE[GH_D] = {"heat", "fan", "window", "co2", "shade", "mist", "lamp", "drip"};

// ---- 生成 JSON ----
typedef struct {
    char text[1700];
    size_t n;
} buf;

static void put(buf *b, const char *format, ...)
{
    va_list v;
    va_start(v, format);
    const int n = vsnprintf(b->text + b->n, sizeof b->text - b->n, format, v);
    va_end(v);
    if (n > 0) b->n += (size_t)n < sizeof b->text - b->n ? (size_t)n : sizeof b->text - b->n - 1;
}

void gh_minute_of(gh_minute *m, const gh_ctrl *c, const gh_fix *f, const gh_sample *s, uint32_t lost)
{
    m->s = *s;
    m->f = *f;
    memcpy(m->plan, c->plan, sizeof m->plan);
    m->slots = c->slots;
    m->lost = lost;
    m->T_set = c->T_set;
    m->RH_set = c->RH_set;
    memcpy(m->light, c->light, sizeof m->light);
    memcpy(m->u, c->u, sizeof m->u);
    for (int z = 0; z < GH_Z; z++) {
        m->manual[z] = 0;
        m->guard[z] = c->guard[z] != 0;
        for (int d = 0; d < GH_D; d++) {
            m->manual[z] |= (c->manual[z][d] >= 0) << d;
            m->left[z][d] = c->until[z][d] > s->t ? (uint16_t)(c->until[z][d] - s->t) : 0;
        }
    }
}

void gh_tell_state(gh_send send, void *to, const char *topic, const gh_minute *m)
{
    buf b = {{0}, 0};
    put(&b, "{\"t\":%lu,\"set\":{\"T\":%.4g,\"RH\":%.4g},\"plan\":[", (unsigned long)m->s.t, (double)m->T_set, (double)m->RH_set);
    for (uint32_t i = 0; i < m->slots && i < GH_PLAN; i++)
        put(&b, "%s[%lu,%.4g,%.4g]", i ? "," : "", (unsigned long)m->plan[i].from, (double)m->plan[i].T, (double)m->plan[i].RH);
    put(&b, "],\"out\":{\"T\":%.1f,\"RH\":%.1f,\"G\":%.0f},\"zones\":[", (double)m->s.To, (double)m->s.RHo, (double)m->s.G);
    for (int z = 0; z < GH_Z; z++) {
        const gh_reading *r = &m->s.zone[z];
        put(&b, "%s{\"T\":%.2f,\"RH\":%.2f,\"CO2\":%.0f,\"soil\":%.1f,\"RHfix\":%.2f,\"CO2fix\":%.0f,\"sd\":%.2f,\"light\":%.1f,", z ? "," : "", (double)r->T,
            (double)r->RH, (double)r->CO2, (double)r->soil, (double)(r->RH - m->f.b[z]), (double)(r->CO2 - m->f.bc[z]), (double)m->f.sd[z], (double)m->light[z]);
        put(&b, "\"doubt\":%d,\"lost\":%d,\"guard\":%d,\"u\":[", (int)(m->f.doubt >> z & 1), (int)(m->lost >> z & 1), m->guard[z]);
        for (int d = 0; d < GH_D; d++) put(&b, "%s%.3g", d ? "," : "", (double)m->u[z][d]);
        put(&b, "],\"manual\":%d,\"left\":[", m->manual[z]);
        for (int d = 0; d < GH_D; d++) put(&b, "%s%d", d ? "," : "", m->left[z][d]);
        put(&b, "]}");
    }
    put(&b, "]}");
    send(to, topic, b.text);
}

static void tell(gh_send send, void *to, const char *topic, const char *format, ...)
{
    char text[240];
    va_list v;
    va_start(v, format);
    vsnprintf(text, sizeof text, format, v);
    va_end(v);
    send(to, topic, text);
}

void gh_tell_events(gh_send send, void *to, uint32_t now, const gh_events *e, uint32_t was, uint32_t lost)
{
    const unsigned long t = now;
    if (e->go != -1) tell(send, to, "car/goal", "{\"id\":%lu,\"zone\":%d,\"t\":%lu}", t, e->go >= 0 ? (int)e->go + 1 : 0, t);
    for (int z = 0; z < GH_Z; z++) {
        if (e->doubt >> z & 1) tell(send, to, "event", "{\"t\":%lu,\"type\":\"doubt\",\"zone\":%d,\"jump\":%.1f}", t, z + 1, (double)e->jump[z]);
        if ((was ^ lost) >> z & 1) tell(send, to, "event", "{\"t\":%lu,\"type\":\"%s\",\"zone\":%d}", t, lost >> z & 1 ? "lost" : "found", z + 1);
    }
    if (e->checked >= 0)
        tell(send, to, "event", "{\"t\":%lu,\"type\":\"check\",\"zone\":%d,\"rh\":%.2f,\"co2\":%.0f,\"before\":%.2f,\"after\":%.2f}", t, (int)e->checked + 1,
             (double)e->rh, (double)e->co2, (double)e->before, (double)e->after);
    if (e->late >= 0) tell(send, to, "event", "{\"t\":%lu,\"type\":\"late\",\"zone\":%d}", t, (int)e->late + 1);
}

void gh_tell_boot(gh_send send, void *to, uint32_t t, const char *why)
{
    tell(send, to, "event", "{\"t\":%lu,\"type\":\"boot\",\"reason\":\"%s\"}", (unsigned long)t, why);
}

void gh_tell_update(gh_send send, void *to, uint32_t t, const char *version, const char *why)
{
    if (why)
        tell(send, to, "event", "{\"t\":%lu,\"type\":\"update\",\"ok\":false,\"why\":\"%s\"}", (unsigned long)t, why);
    else
        tell(send, to, "event", "{\"t\":%lu,\"type\":\"update\",\"ok\":true,\"version\":\"%s\"}", (unsigned long)t, version);
}

// ---- 解析 JSON。仅支持单层对象 {"键": 数值、字符串或 null, …}，嵌套内容一律跳过 ----
static const char *blank(const char *s)
{
    while (*s == ' ' || *s == '\t' || *s == '\r' || *s == '\n') s++;
    return s;
}

// 在最外层查找 key，返回其值的起始位置，不存在时返回 NULL
static const char *find(const char *s, const char *key)
{
    const size_t n = strlen(key);
    int depth = 0;
    bool name = false;                      // 下一个字符串为键名
    for (s = blank(s); *s; s++) {
        if (*s == '"') {
            const char *a = ++s;
            while (*s && *s != '"') s += *s == '\\' && s[1] ? 2 : 1;
            if (!*s) return NULL;
            if (depth == 1 && name && (size_t)(s - a) == n && !memcmp(a, key, n)) {
                s = blank(s + 1);
                return *s == ':' ? blank(s + 1) : NULL;
            }
            name = false;
        } else if (*s == '{' || *s == '[') {
            name = *s == '{';
            depth++;
        } else if (*s == '}' || *s == ']') {
            name = false;
            depth--;
        } else if (*s == ',') {
            name = depth == 1;
        }
    }
    return NULL;
}

static bool number(const char *json, const char *key, float *x)
{
    const char *s = find(json, key);
    char *end;
    if (!s || (*s != '-' && (*s < '0' || *s > '9'))) return false;
    *x = strtof(s, &end);
    return end != s && isfinite(*x);
}

static bool whole(const char *json, const char *key, uint32_t *x)
{
    const char *s = find(json, key);
    char *end;
    if (!s || *s < '0' || *s > '9') return false;
    *x = (uint32_t)strtoul(s, &end, 10);
    return end != s && *end != '.' && *end != 'e' && *end != 'E';
}

static bool same(const char *json, const char *key, const char *word)
{
    const char *s = find(json, key);
    const size_t n = strlen(word);
    return s && *s == '"' && !strncmp(s + 1, word, n) && s[n + 1] == '"';
}

// 读取文件名或版本号：仅允许字母、数字、点和连字符，超出长度时拒绝
static bool word(const char *json, const char *key, char *out, size_t size)
{
    const char *s = find(json, key);
    size_t n = 0;
    if (!s || *s++ != '"') return false;
    while (n < size && ((s[n] >= '0' && s[n] <= '9') || (s[n] >= 'a' && s[n] <= 'z') || (s[n] >= 'A' && s[n] <= 'Z') || s[n] == '.' || s[n] == '-')) n++;
    if (n == 0 || n == size || s[n] != '"') return false;
    memcpy(out, s, n);
    out[n] = 0;
    return true;
}

// 解析设定计划 [[起始分钟, 温度, 湿度], …]，返回时段数，格式错误时返回 0
static uint32_t slots(const char *s, gh_slot *p)
{
    for (uint32_t n = 0; s && n < GH_PLAN; n++) {
        float v[3];
        s = blank(s);
        if (*s++ != (n ? ',' : '[')) return 0;
        s = blank(s);
        if (*s++ != '[') return 0;
        for (int i = 0; i < 3; i++) {
            char *end;
            s = blank(s);
            if (*s < '0' || *s > '9') return 0;
            v[i] = strtof(s, &end);
            s = blank(end);
            if (*s++ != (i < 2 ? ',' : ']')) return 0;
        }
        if (v[0] >= GH_DAY || v[0] != floorf(v[0])) return 0;
        p[n] = (gh_slot){(uint32_t)v[0], v[1], v[2]};
        s = blank(s);
        if (*s == ']') return n + 1;
    }
    return 0;
}

bool gh_read_result(const char *json, gh_result *r)
{
    if (!whole(json, "id", &r->id) || !whole(json, "zone", &r->zone) || !whole(json, "from", &r->from) || !whole(json, "to", &r->to) ||
        !number(json, "RH", &r->RH) || !number(json, "CO2", &r->CO2))
        return false;
    if (r->zone < 1 || r->zone > GH_Z || r->to < r->from || r->RH < 0 || r->RH > 110 || r->CO2 < 0 || r->CO2 > 10000) return false;
    r->zone--;
    return true;
}

// 执行一条指令，成功时返回 NULL，否则返回失败原因
static const char *execute(const char *json, gh_ctrl *c, gh_ask *ask)
{
    float x = -1;
    uint32_t zone = 0, minutes = 0;
    const bool in = whole(json, "zone", &zone) && zone >= 1 && zone <= GH_Z;
    if (same(json, "type", "plan")) {
        gh_slot plan[GH_PLAN] = {{0}};
        const uint32_t n = slots(find(json, "plan"), plan);
        const char *why = n ? gh_plan_wrong(plan, n) : "设定计划格式错误";
        if (why) return why;
        memcpy(c->plan, plan, sizeof plan);
        c->slots = n;
        gh_plan_use(c, c->t);
        return NULL;
    }
    if (same(json, "type", "auto")) {
        memset(c->until, 0, sizeof c->until);
        for (int z = 0; z < GH_Z; z++)
            for (int d = 0; d < GH_D; d++) c->manual[z][d] = -1;
        return NULL;
    }
    if (same(json, "type", "car")) {
        if (!in) return "区号无效";
        ask->zones |= 1u << (zone - 1);
        return NULL;
    }
    if (same(json, "type", "device")) {
        const char *value = find(json, "value"), *time = find(json, "minutes");
        int d = 0;
        if (!in) return "区号无效";
        while (d < GH_D && !same(json, "device", DEVICE[d])) d++;
        if (d == GH_D) return "设备无效";
        if (!value || (strncmp(value, "null", 4) && (!number(json, "value", &x) || x < 0 || x > 1))) return "开度须在 0～1 之间";
        if (time && strncmp(time, "null", 4) && (!whole(json, "minutes", &minutes) || minutes < 1 || minutes > GH_DAY)) return "时长须在 1～1440 分钟之间";
        if (x >= 0 && ask->deaf >> (zone - 1) & 1) return "该分区通信中断，设备无法控制";
        c->manual[zone - 1][d] = x;         // value 为 null 时 x 保持 -1，即恢复自动控制
        c->until[zone - 1][d] = x >= 0 && minutes ? c->t + minutes : 0;
        return NULL;
    }
    if (same(json, "type", "update")) {
        gh_ask a = *ask;
        if (ask->busy || ask->update) return "正在升级，请稍后重试";
        if (!whole(json, "port", &a.port) || a.port < 1 || a.port > 65535 || !word(json, "file", a.file, sizeof a.file) || !word(json, "version", a.to, sizeof a.to))
            return "指令格式错误";
        if (!strcmp(a.to, ask->version)) return "当前已是该版本";
        a.update = true;
        *ask = a;
        return NULL;
    }
    return "指令格式错误";
}

bool gh_do_command(gh_send send, void *to, const char *json, gh_ctrl *c, gh_ask *ask)
{
    uint32_t id = 0;
    if (!whole(json, "id", &id)) return false;                  // 缺少编号时响应无法与指令对应，直接忽略
    const char *why = execute(json, c, ask);
    if (why)
        tell(send, to, "event", "{\"t\":%lu,\"type\":\"reply\",\"id\":%lu,\"ok\":false,\"why\":\"%s\"}", (unsigned long)c->t, (unsigned long)id, why);
    else
        tell(send, to, "event", "{\"t\":%lu,\"type\":\"reply\",\"id\":%lu,\"ok\":true}", (unsigned long)c->t, (unsigned long)id);
    return !why && !same(json, "type", "car") && !same(json, "type", "update");
}
