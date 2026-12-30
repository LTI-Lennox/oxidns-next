// SPDX-License-Identifier: GPL-3.0-or-later

use std::net::IpAddr;
use std::sync::{Arc, OnceLock};
use std::time::Duration;

use async_trait::async_trait;
use bytes::Bytes;
use http::header::{AUTHORIZATION, CACHE_CONTROL, CONTENT_TYPE, COOKIE, HOST};
use http::{HeaderMap, HeaderValue, Method, Request, StatusCode};
use http_body_util::{BodyExt, Full, Limited};
use hyper_util::rt::TokioIo;
use tokio::net::TcpStream;

use super::auth::{AuthPrincipal, constant_time_equal};
use super::{ApiHandler, ApiRegister, ApiResponse, json_error, simple_response};
use crate::infra::error::Result;

/// The Docker supervisor gives both child processes a transient credential.
pub(super) fn internal_request(peer: IpAddr, headers: &HeaderMap) -> bool {
    static TOKEN: OnceLock<Option<String>> = OnceLock::new();
    if !peer.to_canonical().is_loopback() {
        return false;
    }
    let Some(provided) = headers
        .get(AUTHORIZATION)
        .and_then(|value| value.to_str().ok())
        .and_then(|value| value.strip_prefix("Bearer "))
    else {
        return false;
    };
    TOKEN
        .get_or_init(|| {
            std::env::var("OXIDNS_MCP_INTERNAL_TOKEN").ok().filter(|value| {
                value.len() == 64 && value.bytes().all(|byte| byte.is_ascii_hexdigit())
            })
        })
        .as_deref()
        .is_some_and(|expected| constant_time_equal(provided, expected))
}

pub(super) fn internal_route(method: &Method, path: &str) -> bool {
    match *method {
        Method::GET => {
            if matches!(
                path,
                "/health" | "/system" | "/build" | "/reload/status" | "/metrics"
                    | "/logs" | "/logs/stream" | "/config" | "/mcp/dns-targets"
            ) {
                return true;
            }
            let Some(rest) = path.strip_prefix("/plugins/") else {
                return false;
            };
            let Some((tag, subpath)) = rest.split_once('/') else {
                return false;
            };
            !tag.is_empty()
                && (matches!(
                    subpath,
                    "records" | "stats/plugins" | "stats/top_clients" | "stats/top_qnames"
                        | "stats/qtype" | "stats/rcode" | "stats/latency" | "stats/timeseries"
                ) || subpath.strip_prefix("records/").is_some_and(|id| id.parse::<u64>().is_ok()))
        }
        Method::POST => matches!(path, "/config/validate" | "/reload"),
        Method::PUT => path == "/config",
        _ => false,
    }
}

struct McpSettings;

#[async_trait]
impl ApiHandler for McpSettings {
    async fn handle(&self, request: Request<Bytes>) -> ApiResponse {
        let Some(principal) = request.extensions().get::<AuthPrincipal>() else {
            return json_error(
                StatusCode::FORBIDDEN,
                "mcp_login_required",
                "MCP settings require an authenticated WebUI session",
            );
        };
        let mut outbound = Request::builder()
            .method(request.method())
            .uri("/settings")
            .header(HOST, "127.0.0.1:9200")
            .header("X-CSRF-Token", principal.csrf_token.as_str())
            .header(CONTENT_TYPE, "application/json");
        if let Some(cookie) = request.headers().get(COOKIE) {
            outbound = outbound.header(COOKIE, cookie);
        }
        let Ok(outbound) = outbound.body(Full::new(request.into_body())) else {
            return json_error(StatusCode::BAD_REQUEST, "invalid_request", "Invalid request");
        };

        let result = tokio::time::timeout(Duration::from_secs(5), async {
            let socket = TcpStream::connect(("127.0.0.1", 9200)).await.ok()?;
            let (mut sender, connection) = hyper::client::conn::http1::handshake(
                TokioIo::new(socket),
            )
            .await
            .ok()?;
            let mut driver = tokio::task::JoinSet::new();
            driver.spawn(connection);
            async {
                let response = sender.send_request(outbound).await.ok()?;
                let status = response.status();
                let body = Limited::new(response.into_body(), 16 * 1024)
                    .collect()
                    .await
                    .ok()?
                    .to_bytes();
                Some((status, body))
            }
            .await
        })
        .await;
        if let Ok(Some((status, body))) = result {
            let mut response = simple_response(status, body);
            response.headers_mut().insert(
                CONTENT_TYPE,
                HeaderValue::from_static("application/json"),
            );
            response.headers_mut().insert(
                CACHE_CONTROL,
                HeaderValue::from_static("no-store"),
            );
            return response;
        }
        json_error(
            StatusCode::BAD_GATEWAY,
            "mcp_unavailable",
            "Start the MCP service on port 9200",
        )
    }
}

pub(super) fn register_routes(register: &ApiRegister) -> Result<()> {
    for method in [Method::GET, Method::PUT] {
        register.register_route(method, "/mcp/settings", Arc::new(McpSettings))?;
    }
    Ok(())
}
