//! 账号与登录。登录成功后签发随机令牌，客户端的后续请求均须携带
use crate::store::Store;
use crate::{Refuse, Reply, lock, no};
use base64::prelude::{BASE64_URL_SAFE_NO_PAD, Engine};
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::borrow::Cow;
use std::collections::HashMap;
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

const KEEP: i64 = 7 * 86400; // 令牌的闲置有效期，s
const TOUCH: i64 = 600; // 令牌续期写入数据库的最小间隔，s
const LOCK: Duration = Duration::from_secs(60);
const TRIES: u32 = 5;
const COST: u32 = 10; // BCrypt 强度，单次计算需数十毫秒，用于抑制暴力破解
const WRONG: Refuse = Refuse(401, Cow::Borrowed("用户名或密码错误"));

#[derive(Clone, Copy, PartialEq, Debug, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Role {
    Owner,
    Operator,
    Viewer,
}

#[derive(Serialize)]
pub struct Login {
    pub token: String,
    pub name: String,
    pub role: Role,
}

pub struct Auth {
    store: Arc<Store>,
    nobody: String, // 用户名不存在时用于等量计算的哈希，避免通过响应时间判断账号是否存在
    misses: Mutex<HashMap<String, (u32, Instant)>>,
}

impl Auth {
    pub fn new(store: Arc<Store>) -> Auth {
        Auth { store, nobody: bcrypt::hash("no such account", COST).unwrap_or_default(), misses: Mutex::default() }
    }

    /// 创建首个账号，角色为管理员
    pub fn setup(&self, name: &str, password: &str) -> Reply<Login> {
        const TAKEN: Refuse = Refuse(409, Cow::Borrowed("系统已初始化，请直接登录"));
        if !self.store.no_account()? {
            return Err(TAKEN);
        }
        let (name, hash) = (tidy(name)?, hash(password)?);
        if self.store.first_account(&name, &hash)? { self.enter(name, &hash, Role::Owner) } else { Err(TAKEN) }
    }

    pub fn login(&self, name: &str, password: &str) -> Reply<Login> {
        let name = name.trim();
        if name.chars().count() > 20 {
            return Err(WRONG);
        }
        let (hash, role) = self.verify(name, password)?.ok_or(WRONG)?;
        self.enter(name.into(), &hash, role)
    }

    /// 校验用户名与密码，通过时返回密码的 BCrypt 哈希与角色
    fn verify(&self, name: &str, password: &str) -> Reply<Option<(String, Role)>> {
        {
            let mut misses = lock(&self.misses);
            misses.retain(|_, (_, last)| last.elapsed() < LOCK);
            let (count, last) = misses.entry(name.into()).or_insert((0, Instant::now()));
            if *count >= TRIES {
                return no(429, "尝试次数过多，请 1 分钟后重试");
            }
            (*count, *last) = (*count + 1, Instant::now()); // 先计为失败，校验通过后清除，使并发尝试同样受次数限制
        }
        let one = self.store.account(name)?;
        let same = bcrypt::verify(password, one.as_ref().map_or(&self.nobody, |a| &a.0)).unwrap_or(false);
        let one = one.filter(|_| same);
        if one.is_some() {
            lock(&self.misses).remove(name);
        }
        Ok(one)
    }

    fn enter(&self, name: String, hash: &str, role: Role) -> Reply<Login> {
        let (token, now) = (BASE64_URL_SAFE_NO_PAD.encode(random::<32>()?), now());
        if self.store.enter(&digest(&token), &name, hash, now, now - KEEP)? { Ok(Login { token, name, role }) } else { Err(WRONG) }
    }

    /// 查询令牌对应的用户名与角色，令牌失效时返回 None
    pub fn who(&self, token: &str) -> Reply<Option<(String, Role)>> {
        let (token, now) = (digest(token), now());
        let Some((name, role, used)) = self.store.login(&token)?.filter(|(_, _, used)| used + KEEP > now) else { return Ok(None) };
        if used + TOUCH < now {
            self.store.touch(&token, &name, now)?;
        }
        Ok(Some((name, role)))
    }

    pub fn logout(&self, token: &str) -> Reply<()> {
        Ok(self.store.leave(&digest(token))?)
    }

    /// 修改本人密码。仅保留当前登录，其他登录全部失效
    pub fn change(&self, name: &str, token: &str, old: &str, new: &str) -> Reply<()> {
        if self.verify(name, old)?.is_none() {
            return no(400, "原密码错误");
        }
        Ok(self.store.set_password(name, &hash(new)?, &digest(token)).map(drop)?)
    }

    /// 重置密码并返回随机生成的新密码，该账号的全部登录失效
    pub fn reset(&self, name: &str) -> Reply<String> {
        let password = hex(&random::<5>()?); // 仅含数字和 a～f，便于抄录
        if self.store.set_password(name, &hash(&password)?, "")? {
            return Ok(password);
        }
        let all: Vec<_> = self.store.members()?.iter().filter_map(|m| m["name"].as_str().map(String::from)).collect();
        no(
            404,
            if all.is_empty() {
                "尚未创建账号，请在网页端完成初始化".into()
            } else {
                format!("账号“{name}”不存在，现有账号：{}", all.join("、"))
            },
        )
    }

    // ---- 成员管理 ----
    pub fn add(&self, name: &str, password: &str, role: Role) -> Reply<String> {
        let name = tidy(name)?;
        if self.store.add_account(&name, &hash(password)?, role)? { Ok(name) } else { no(409, "用户名已存在") }
    }

    /// 修改其他成员的角色或密码，该成员的全部登录失效
    pub fn edit(&self, name: &str, role: Option<Role>, password: Option<&str>) -> Reply<()> {
        let hash = password.map(hash).transpose()?;
        if self.store.account(name)?.is_none() {
            return no(404, "账号不存在或已被删除");
        }
        if let Some(role) = role
            && !self.store.set_role(name, role)?
        {
            return no(409, "至少需要保留一名管理员");
        }
        if let Some(hash) = hash {
            self.store.set_password(name, &hash, "")?;
        }
        Ok(())
    }

    pub fn remove(&self, name: &str) -> Reply<()> {
        if self.store.account(name)?.is_none() {
            return no(404, "账号不存在或已被删除");
        }
        if self.store.drop_account(name)? { Ok(()) } else { no(409, "至少需要保留一名管理员") }
    }
}

/// 规范化并校验用户名。用户名用于 URL 路径，不允许包含斜杠、问号等字符
fn tidy(name: &str) -> Reply<String> {
    let name = name.trim();
    if !(1..=20).contains(&name.chars().count()) {
        return no(400, "用户名长度须为 1～20 个字符");
    }
    if !name.contains(char::is_alphanumeric) || !name.chars().all(|c| c.is_alphanumeric() || " ·-_.@".contains(c)) {
        return no(400, "用户名只能包含文字、数字、空格和 · - _ . @");
    }
    Ok(name.into())
}

fn hash(password: &str) -> Reply<String> {
    if password.chars().count() < 8 {
        return no(400, "密码长度不能少于 8 位");
    }
    if password.len() > 72 {
        return no(400, "密码过长"); // BCrypt 仅处理前 72 字节
    }
    bcrypt::hash(password, COST).map_err(|_| Refuse(400, "密码包含不支持的字符".into()))
}

/// 由系统安全随机源生成 N 字节
pub fn random<const N: usize>() -> Reply<[u8; N]> {
    let mut b = [0; N];
    getrandom::fill(&mut b).map_err(|_| Refuse(500, "随机数生成失败，请稍后重试".into()))?;
    Ok(b)
}

pub fn hex(b: &[u8]) -> String {
    b.iter().map(|b| format!("{b:02x}")).collect()
}

/// 数据库仅保存令牌的 SHA-256，即使数据库泄露也无法用于登录
fn digest(token: &str) -> String {
    hex(&Sha256::digest(token))
}

fn now() -> i64 {
    chrono::Utc::now().timestamp()
}
