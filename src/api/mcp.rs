// SPDX-License-Identifier: GPL-3.0-or-later

use std::sync::Arc;
use std::time::Duration;

use async_trait::async_trait;
use bytes::Bytes;
use http::header::{CACHE_CONTROL, CONTENT_TYPE, COOKIE, HOST};
use http::{HeaderValue, Method, Request, StatusCode};
use http_body_util::{BodyExt, Full, Limited};
use hyper_util::rt::TokioIo;
use tokio::net::TcpStream;

use super::auth::AuthPrincipal;
use super::{ApiHandler, ApiRegister, ApiResponse, json_error, simple_response};
use crate::infra::error::Result;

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
