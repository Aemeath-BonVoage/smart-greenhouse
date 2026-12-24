//! 与 MQTT 服务器的连接，断开后每秒重连一次
use crate::hub::Hub;
use crate::{Reply, calm, log, no};
use rumqttc::{Client, Event, MqttOptions, Packet, QoS};
use std::env::var;
use std::sync::Arc;
use std::thread;
use std::time::Duration;

const ROOT: &str = "greenhouse/";

/// 发布一条消息，主题格式为 棚号/command
pub type Publish = Box<dyn Fn(&str, &str) -> Reply<()> + Send + Sync>;

/// 在独立线程中接收消息，返回发布消息的函数。未连接时直接返回错误而不排队，避免过期指令在重连后执行
pub fn connect(host: &str, port: u16, hub: Arc<Hub>) -> Publish {
    let mut o = MqttOptions::new("greenhouse-server", host, port);
    o.set_keep_alive(Duration::from_secs(10));
    o.set_max_packet_size(256 << 20, 1 << 20); // 默认收到超过 10 KB 的消息即断开连接，单条异常消息会影响后续消息
    // 采用持久会话，后端停止期间由 MQTT 服务器保留消息；消息处理完成后才确认，进程异常终止时未确认的消息会重新投递
    o.set_clean_session(false);
    o.set_manual_acks(true);
    if let Ok(user) = var("GH_MQTT_USER") {
        o.set_credentials(user, var("GH_MQTT_PASSWORD").unwrap_or_default());
    }
    let (client, mut line) = Client::new(o, 70_000); // 未确认的消息最多 65535 条，队列足以容纳全部确认
    let (c, h) = (client.clone(), hub.clone());
    thread::spawn(move || {
        // 每次订阅时服务器会重发保留消息。接入新大棚后重新订阅，以补收此前已到达的保留消息
        let subscribe = || drop(c.try_subscribe(format!("{ROOT}+/#"), QoS::AtLeastOnce));
        let mut told = false; // 连续连接失败时，日志仅记录一次
        while let Ok(e) = line.recv() {
            match e {
                Ok(Event::Incoming(Packet::Publish(m))) => {
                    let new = calm("处理消息", || {
                        m.topic.strip_prefix(ROOT).and_then(|t| t.split_once('/')).is_some_and(|(id, topic)| h.receive(id, topic, &m.payload, m.dup))
                    });
                    let _ = c.try_ack(&m);
                    if new == Some(true) {
                        subscribe();
                    }
                }
                Ok(Event::Incoming(Packet::ConnAck(_))) => {
                    subscribe();
                    h.link(true);
                    told = false;
                    log!("已连接 MQTT 服务器");
                }
                Ok(_) => {}
                Err(e) => {
                    if h.linked() {
                        h.link(false);
                    }
                    line.eventloop.clean();
                    line.eventloop.pending.clear(); // 丢弃断开前未发出的指令，原因同上
                    if !told {
                        log!("MQTT 连接失败，每秒重试：{e}");
                    }
                    told = true;
                    thread::sleep(Duration::from_secs(1));
                }
            }
        }
    });
    Box::new(move |topic, text| {
        let sent = hub.linked() && client.try_publish(format!("{ROOT}{topic}"), QoS::AtLeastOnce, false, text).is_ok();
        if sent { Ok(()) } else { no(503, "MQTT 服务器未连接，请稍后重试") }
    })
}
