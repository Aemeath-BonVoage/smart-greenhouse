//! 客户端的 HTTP 与 WebSocket 接口，格式见 docs/protocol.md
use crate::auth::{Auth, Login, Role};
use crate::command::{self, Command, Sim};
use crate::hub::Hub;
use crate::mqtt::Publish;
use crate::store::{Firmware, Note, NoteKind, Store};
use crate::{BROKEN, Refuse, Reply, export, firmware, log, message, no, notify};
use axum::body::{Body, Bytes};
use axum::extract::rejection::{BytesRejection, PathRejection, QueryRejection};
use axum::extract::ws::WebSocketUpgrade;
use axum::extract::{DefaultBodyLimit, FromRequestParts, Path, Query, Request, State};
use axum::http::header::{AUTHORIZATION, CONTENT_DISPOSITION, CONTENT_TYPE, HeaderName};
use axum::http::request::Parts;
use axum::http::{HeaderValue, Method, StatusCode};
use axum::middleware::map_response;
use axum::response::{IntoResponse, Response};
use axum::routing::{any, delete, get, post};
use axum::{Json, Router};
use serde::Deserialize;
use serde::de::DeserializeOwned;
use serde_json::{Value, json};
use std::borrow::Cow;
use std::sync::Arc;
use std::time::{Duration, Instant};
use tokio::sync::Semaphore;
use tower_http::cors::{Any, CorsLayer};
use tower_http::services::{ServeDir, ServeFile};

pub struct App {
    pub store: Arc<Store>,
    pub hub: Arc<Hub>,
    pub auth: Auth,
    pub publish: Publish,
    pub port: u16, // 监听端口，控制器由此端口下载固件
    pub since: Instant,
}

type On = State<Arc<App>>;
type Got = Result<Bytes, BytesRejection>;
const DONE: StatusCode = StatusCode::NO_CONTENT;
const UNREADABLE: Refuse = Refuse(400, Cow::Borrowed("请求内容或参数格式错误"));
const LOST: Refuse = Refuse(404, Cow::Borrowed("记录不存在或已被删除"));

pub fn router(app: Arc<App>, web: &std::path::Path) -> Router {
    // 手机 APP 与后端不同源，须允许跨源请求。登录凭令牌而非 cookie，放开来源不会引入跨站请求伪造
    let cors = CorsLayer::new()
        .allow_origin(Any)
        .allow_methods([Method::GET, Method::POST, Method::DELETE])
        .allow_headers([AUTHORIZATION, CONTENT_TYPE])
        .expose_headers([CONTENT_DISPOSITION]);
    let api = Router::new()
        .route("/health", get(health))
        .route("/setup", get(needed).post(setup))
        .route("/login", post(login))
        .route("/logout", post(logout))
        .route("/me", get(me))
        .route("/password", post(password))
        .route("/members", get(members).post(add_member))
        .route("/members/{name}", post(edit_member).delete(drop_member))
        .route("/houses", get(houses))
        .route("/houses/{id}", delete(drop_house))
        .route("/state", get(state))
        .route("/history", get(history))
        .route("/days", get(days))
        .route("/export", get(table))
        .route("/events", get(events))
        .route("/alarms", get(alarms))
        .route("/alarms/seen", post(see_all))
        .route("/alarms/{id}/seen", post(see))
        .route("/settings", get(settings).post(change))
        .route("/notify/test", post(test_robot))
        .route("/notes", get(notes).post(add_note))
        .route("/notes/{id}", delete(drop_note))
        .route("/commands", get(commands).post(send))
        .route("/firmware", get(latest_firmware).post(upload).layer(DefaultBodyLimit::max(firmware::MOST)))
        .route("/sim", post(sim))
        .fallback(async || Refuse(404, "接口不存在".into()))
        .method_not_allowed_fallback(async || Refuse(405, "请求方法不支持".into()))
        .layer(DefaultBodyLimit::max(10_000))
        .layer(cors);
    Router::new()
        .nest("/api", api)
        .route("/ws/state", any(live))
        .route("/firmware/{file}", get(download))
        .fallback_service(ServeDir::new(web))
        .layer(map_response(guard))
        .with_state(app)
}

/// 公共响应头：禁止推测内容类型，禁止被其他网站嵌入，不向其他网站发送 Referer；每次使用缓存前须向服务器确认，部署新版本后刷新即生效
async fn guard(mut r: Response) -> Response {
    for (k, v) in [("x-content-type-options", "nosniff"), ("x-frame-options", "DENY"), ("referrer-policy", "no-referrer"), ("cache-control", "no-cache")] {
        r.headers_mut().insert(HeaderName::from_static(k), HeaderValue::from_static(v));
    }
    r
}

// ---- 用户身份与目标大棚 ----
/// 已登录的用户
struct User {
    name: String,
    role: Role,
    token: String,
}
/// 有操作权限的用户：管理员和操作员
struct Worker(User);
struct Owner(User);

impl FromRequestParts<Arc<App>> for User {
    type Rejection = Refuse;

    async fn from_request_parts(q: &mut Parts, app: &Arc<App>) -> Reply<User> {
        let token = q.headers.get(AUTHORIZATION).and_then(|h| h.to_str().ok()?.strip_prefix("Bearer ")).unwrap_or_default();
        let (name, role) = app.auth.who(token)?.ok_or(Refuse(401, "登录已失效，请重新登录".into()))?;
        Ok(User { name, role, token: token.into() })
    }
}

impl FromRequestParts<Arc<App>> for Worker {
    type Rejection = Refuse;

    async fn from_request_parts(q: &mut Parts, app: &Arc<App>) -> Reply<Worker> {
        let user = User::from_request_parts(q, app).await?;
        if user.role == Role::Viewer { no(403, "当前账号为只读权限") } else { Ok(Worker(user)) }
    }
}

impl FromRequestParts<Arc<App>> for Owner {
    type Rejection = Refuse;

    async fn from_request_parts(q: &mut Parts, app: &Arc<App>) -> Reply<Owner> {
        let user = User::from_request_parts(q, app).await?;
        if user.role == Role::Owner { Ok(Owner(user)) } else { no(403, "该操作需要管理员权限") }
    }
}

/// 目标大棚的棚号。未指定时取第一座；尚未接入大棚时为空，查询结果均为空
struct At(String);

impl FromRequestParts<Arc<App>> for At {
    type Rejection = Refuse;

    async fn from_request_parts(q: &mut Parts, app: &Arc<App>) -> Reply<At> {
        #[derive(Deserialize)]
        struct Which {
            house: Option<String>,
        }
        let Query(w) = Query::<Which>::try_from_uri(&q.uri).map_err(|_| UNREADABLE)?;
        match w.house.filter(|h| !h.is_empty()) {
            None => Ok(At(app.hub.first().unwrap_or_default())),
            Some(id) if app.hub.has(&id) => Ok(At(id)),
            Some(_) => no(404, "大棚不存在"),
        }
    }
}

// ---- 公用函数 ----
fn read<T: DeserializeOwned>(body: Got) -> Reply<T> {
    let body = body.map_err(|e| if e.status() == StatusCode::PAYLOAD_TOO_LARGE { Refuse(413, "请求内容过长".into()) } else { UNREADABLE })?;
    serde_json::from_slice(&body).map_err(|_| UNREADABLE)
}

/// 将耗时操作移至阻塞线程池执行，避免阻塞其他请求
pub async fn aside<T: Send + 'static>(f: impl FnOnce() -> Reply<T> + Send + 'static) -> Reply<T> {
    tokio::task::spawn_blocking(f).await.unwrap_or_else(|e| {
        log!("内部错误：{e}");
        Err(BROKEN)
    })
}

/// 密码哈希计算占用 CPU 较多，最多并发 2 个，避免暴力破解影响其他请求
async fn secret<T: Send + 'static>(f: impl FnOnce() -> Reply<T> + Send + 'static) -> Reply<T> {
    static TURN: Semaphore = Semaphore::const_new(2);
    let _turn = TURN.acquire().await;
    aside(f).await
}

fn raw(text: String) -> Response {
    ([(CONTENT_TYPE, "application/json")], text).into_response()
}

#[derive(Deserialize)]
struct Page {
    before: Option<i64>,
    limit: Option<u32>,
}

impl Page {
    fn read(q: Result<Query<Page>, QueryRejection>) -> Reply<(Option<i64>, u32)> {
        let Query(p) = q.map_err(|_| UNREADABLE)?;
        Ok((p.before, p.limit.unwrap_or(50).clamp(1, 200)))
    }
}

/// 解析并校验时间范围，最长 31 天。day 为一天包含的时间单位数
fn span(q: Result<Query<Span>, QueryRejection>, day: u32) -> Reply<(u32, u32)> {
    let Query(Span { from, to }) = q.map_err(|_| UNREADABLE)?;
    if to < from {
        return no(400, "结束时间不能早于开始时间");
    }
    if to > message::LAST / (1440 / day) {
        return no(400, "时间超出有效范围");
    }
    if to - from >= 31 * day { no(400, "单次查询不能超过 31 天") } else { Ok((from, to)) }
}

#[derive(Deserialize)]
struct Span {
    from: u32,
    to: u32,
}

async fn health(State(app): On) -> Json<Value> {
    Json(json!({"version": env!("CARGO_PKG_VERSION"), "up": app.since.elapsed().as_secs(), "mqtt": app.hub.linked()}))
}

// ---- 账号 ----
#[derive(Deserialize)]
#[serde(default, deny_unknown_fields)]
struct Who {
    name: String,
    password: String,
    role: Role,
}

impl Default for Who {
    fn default() -> Who {
        Who { name: String::new(), password: String::new(), role: Role::Viewer }
    }
}

async fn needed(State(app): On) -> Reply<Json<Value>> {
    Ok(Json(json!({"needed": app.store.no_account()?})))
}

async fn setup(State(app): On, body: Got) -> Reply<Json<Login>> {
    let who: Who = read(body)?;
    secret(move || app.auth.setup(&who.name, &who.password)).await.map(Json)
}

async fn login(State(app): On, body: Got) -> Reply<Json<Login>> {
    let who: Who = read(body)?;
    secret(move || app.auth.login(&who.name, &who.password)).await.map(Json)
}

async fn logout(State(app): On, user: User) -> Reply<StatusCode> {
    app.auth.logout(&user.token)?;
    app.hub.live.check();
    Ok(DONE)
}

async fn me(user: User) -> Json<Value> {
    Json(json!({"name": user.name, "role": user.role}))
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Renew {
    old: String,
    new: String,
}

async fn password(State(app): On, user: User, body: Got) -> Reply<StatusCode> {
    let p: Renew = read(body)?;
    secret(move || {
        app.auth.change(&user.name, &user.token, &p.old, &p.new)?;
        app.hub.live.check();
        Ok(DONE)
    })
    .await
}

async fn members(State(app): On, _: Owner) -> Reply<Json<Vec<Value>>> {
    Ok(Json(app.store.members()?))
}

async fn add_member(State(app): On, Owner(me): Owner, body: Got) -> Reply<StatusCode> {
    let who: Who = read(body)?;
    secret(move || {
        let name = app.auth.add(&who.name, &who.password, who.role)?;
        app.hub.record("", &me.name, "member", json!({"do": "add", "name": name, "role": who.role}))?;
        Ok(DONE)
    })
    .await
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Edit {
    role: Option<Role>,
    password: Option<String>,
}

type Name = Result<Path<String>, PathRejection>;

async fn edit_member(State(app): On, Owner(me): Owner, name: Name, body: Got) -> Reply<StatusCode> {
    let (Path(name), e): (_, Edit) = (name.map_err(|_| UNREADABLE)?, read(body)?);
    if e.role.is_some() == e.password.is_some() {
        return no(400, "每次只能修改角色或密码中的一项");
    }
    secret(move || {
        app.auth.edit(&name, e.role, e.password.as_deref())?;
        app.hub.live.check();
        // 操作记录不含密码
        let what = if let Some(role) = e.role { json!({"do": "role", "name": name, "role": role}) } else { json!({"do": "password", "name": name}) };
        app.hub.record("", &me.name, "member", what)?;
        Ok(DONE)
    })
    .await
}

async fn drop_member(State(app): On, Owner(me): Owner, name: Name) -> Reply<StatusCode> {
    let Path(name) = name.map_err(|_| UNREADABLE)?;
    if name == me.name {
        return no(400, "不能删除当前登录的账号");
    }
    app.auth.remove(&name)?;
    app.hub.live.check();
    app.hub.record("", &me.name, "member", json!({"do": "remove", "name": name}))?;
    Ok(DONE)
}

// ---- 数据 ----
async fn houses(State(app): On, _: User) -> Reply<Response> {
    app.hub.list().map(raw)
}

async fn drop_house(State(app): On, Owner(me): Owner, id: Name) -> Reply<StatusCode> {
    let Path(id) = id.map_err(|_| UNREADABLE)?;
    aside(move || app.hub.remove(&id, &me.name).map(|_| DONE)).await
}

async fn state(State(app): On, _: User, At(house): At) -> Reply<Response> {
    app.hub.latest(&house).map(raw)
}

#[derive(Deserialize)]
struct Curve {
    zone: u32,
    from: u32,
    to: u32,
    #[serde(default)]
    stats: u8, // 为 1 时返回统计值。1.1.0 及以前的客户端不请求，也无法处理该字段
}

async fn history(State(app): On, _: User, At(house): At, q: Result<Query<Curve>, QueryRejection>) -> Reply<Json<Value>> {
    let Query(Curve { zone, from, to, stats }) = q.map_err(|_| UNREADABLE)?;
    if !(1..=4).contains(&zone) {
        return no(400, "区号须为 1～4");
    }
    if to < from {
        return no(400, "结束时间不能早于开始时间");
    }
    let wet = wet_limit(&app, &house);
    let mut data = aside(move || Ok(app.store.history(&house, zone, from, to, wet)?)).await?;
    if stats == 0 && let Some(all) = data.as_object_mut() {
        all.remove("stats");
    }
    Ok(Json(data))
}

/// 湿度报警阈值，用于统计超限时长
fn wet_limit(app: &App, house: &str) -> f64 {
    app.hub.settings(house).ok().and_then(|s| s.wet()).unwrap_or(90.0)
}

async fn days(State(app): On, _: User, At(house): At, q: Result<Query<Span>, QueryRejection>) -> Reply<Json<Vec<Value>>> {
    let (from, to) = span(q, 1)?;
    let wet = wet_limit(&app, &house);
    aside(move || Ok(app.store.days(&house, from, to, wet)?)).await.map(Json)
}

async fn table(State(app): On, _: User, At(house): At, q: Result<Query<Span>, QueryRejection>) -> Reply<Response> {
    let (from, to) = span(q, 1440)?;
    let settings = app.hub.settings(&house)?;
    let day = |t| crate::date(t).format("%Y%m%d").to_string();
    let name = format!("attachment; filename=\"greenhouse-{house}-{}-{}.csv\"", day(from), day(to));
    Ok(([(CONTENT_TYPE, "text/csv; charset=utf-8".into()), (CONTENT_DISPOSITION, name)], export::csv(app, house, &settings, from, to)).into_response())
}

async fn events(State(app): On, _: User, At(house): At, q: Result<Query<Page>, QueryRejection>) -> Reply<Json<Vec<Value>>> {
    let (before, limit) = Page::read(q)?;
    Ok(Json(app.store.events(&house, before.unwrap_or(i64::MAX), limit)?))
}

// ---- 报警与设置 ----
async fn alarms(State(app): On, _: User, At(house): At, q: Result<Query<Page>, QueryRejection>) -> Reply<Json<Value>> {
    let (before, limit) = Page::read(q)?;
    Ok(Json(json!(app.store.alarms(&house, before.unwrap_or(i64::MAX), limit)?)))
}

type Id = Result<Path<i64>, PathRejection>;

async fn see(State(app): On, Worker(me): Worker, At(house): At, id: Id) -> Reply<StatusCode> {
    app.hub.see(&house, Some(id.map_err(|_| LOST)?.0), &me.name).map(|()| DONE)
}

async fn see_all(State(app): On, Worker(me): Worker, At(house): At) -> Reply<StatusCode> {
    app.hub.see(&house, None, &me.name).map(|()| DONE)
}

async fn settings(State(app): On, me: User, At(house): At) -> Reply<Json<Value>> {
    let s = app.hub.settings(&house)?;
    Ok(Json(if me.role == Role::Owner { json!(s) } else { s.open() }))
}

async fn change(State(app): On, Owner(me): Owner, At(house): At, body: Got) -> Reply<Json<Value>> {
    Ok(Json(json!(app.hub.change(&house, read(body)?, &me.name)?)))
}

async fn test_robot(State(app): On, _: Owner, At(house): At) -> Reply<Json<Value>> {
    let s = app.hub.settings(&house)?;
    let text = notify::titled(&s.name, "测试消息，群机器人推送配置成功");
    let why = aside(move || Ok(app.hub.notify.test(&s.notify, &text).err())).await?;
    Ok(Json(json!({"ok": why.is_none(), "why": why})))
}

// ---- 农事记录 ----
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct NewNote {
    t: u32,
    zone: u8,
    kind: NoteKind,
    #[serde(default)]
    text: String,
}

async fn notes(State(app): On, _: User, At(house): At, q: Result<Query<Page>, QueryRejection>) -> Reply<Json<Vec<Note>>> {
    let (before, limit) = Page::read(q)?;
    Ok(Json(app.store.notes(&house, before, limit)?))
}

async fn add_note(State(app): On, Worker(me): Worker, At(house): At, body: Got) -> Reply<Json<Note>> {
    app.hub.settings(&house)?; // 尚未接入大棚时返回 404
    let NewNote { t, zone, kind, text } = read(body)?;
    let text = text.trim();
    if zone > 4 {
        return no(400, "区号须为 0～4，0 表示整棚");
    }
    if t > message::LAST {
        return no(400, "时间无效");
    }
    if text.chars().count() > 500 {
        return no(400, "内容不能超过 500 字");
    }
    if text.is_empty() && kind == NoteKind::Other {
        return no(400, "请填写内容");
    }
    let mut n = Note { id: 0, t, zone, kind, text: text.into(), who: me.name };
    n.id = app.store.add_note(&house, &n)?;
    app.hub.live.push("note", &house, &json!(n).to_string());
    Ok(Json(n))
}

async fn drop_note(State(app): On, Worker(me): Worker, At(house): At, id: Id) -> Reply<StatusCode> {
    let Path(id) = id.map_err(|_| LOST)?;
    let who = app.store.note_by(&house, id)?.ok_or(LOST)?;
    if who != me.name && me.role != Role::Owner {
        return no(403, "只能删除本人添加的记录");
    }
    app.store.drop_note(id)?;
    app.hub.live.push("note", &house, &json!({"id": id, "gone": true}).to_string());
    Ok(DONE)
}

// ---- 指令 ----
async fn commands(State(app): On, _: User, At(house): At, q: Result<Query<Page>, QueryRejection>) -> Reply<Json<Vec<Value>>> {
    let (before, limit) = Page::read(q)?;
    Ok(Json(app.store.commands(&house, before.unwrap_or(i64::MAX), limit)?))
}

async fn send(State(app): On, Worker(me): Worker, At(house): At, body: Got) -> Reply<Json<Value>> {
    let c = command::read::<Command>(read(body)?)?.trim()?;
    let mut whole = json!(c);
    let mut note = whole.clone();
    if matches!(c, Command::Update {}) {
        if me.role != Role::Owner {
            return no(403, "升级控制器需要管理员权限");
        }
        let Some(f) = app.store.firmware()? else { return no(409, "尚未上传固件") };
        whole["port"] = app.port.into();
        whole["file"] = f.file.into();
        whole["version"] = f.version.as_str().into();
        note["version"] = f.version.into(); // 不记录文件名：凭文件名即可下载固件，而操作记录对所有用户可见
    }
    let id = app.hub.issue(&house, &me.name, &note)?;
    whole["id"] = id.into();
    if let Err(e) = (app.publish)(&format!("{house}/command"), &whole.to_string()) {
        app.hub.give_up(&house, id, &e.1)?;
        return Err(e);
    }
    tokio::spawn(async move {
        tokio::time::sleep(Duration::from_secs(10)).await;
        app.hub.give_up(&house, id, "控制器响应超时")
    });
    Ok(Json(json!({"id": id})))
}

/// 仿真控制台指令：调整仿真速度，模拟开门、洒水、传感器偏差突变与通信中断
async fn sim(State(app): On, _: Worker, At(house): At, body: Got) -> Reply<StatusCode> {
    let s: Sim = command::read(read(body)?)?;
    if !app.hub.online_now(&house).sim {
        return no(503, "仿真程序未连接");
    }
    (app.publish)(&format!("{house}/sim"), &json!(s).to_string())?;
    Ok(DONE)
}

// ---- 固件 ----
async fn latest_firmware(State(app): On, _: User) -> Reply<Json<Option<Firmware>>> {
    Ok(Json(app.store.firmware()?))
}

async fn upload(State(app): On, Owner(me): Owner, body: Got) -> Reply<Json<Firmware>> {
    let body = body.map_err(|e| if e.status() == StatusCode::PAYLOAD_TOO_LARGE { Refuse(413, "固件大小不能超过 2 MB".into()) } else { UNREADABLE })?;
    aside(move || {
        let f = firmware::save(&app.store, &body, &me.name)?;
        app.hub.record("", &me.name, "firmware", json!({"version": f.version, "size": f.size}))?;
        Ok(Json(f))
    })
    .await
}

/// 供控制器下载固件，无需登录，由随机文件名防止猜测。仅提供数据库中登记的文件，避免路径穿越
async fn download(State(app): On, file: Name, q: Request) -> Reply<Response> {
    let Path(file) = file.map_err(|_| LOST)?;
    if !app.store.has_firmware(&file)? {
        return no(404, "固件不存在或已被替换");
    }
    let r = ServeFile::new(app.store.beside("firmware").join(file)).try_call(q).await;
    r.map(|r| r.map(Body::new)).map_err(|e| {
        log!("固件读取失败：{e}");
        BROKEN
    })
}

// ---- 实时推送 ----
async fn live(State(app): On, ws: WebSocketUpgrade) -> Response {
    ws.max_message_size(4096).on_upgrade(async move |s| app.hub.live.welcome(s, &app.auth, app.hub.first()).await)
}
