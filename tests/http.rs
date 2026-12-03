//! HTTP surface tests. No network: every request either hits a static route,
//! fails JSON extraction, or is refused by the SSRF guard before fetching.

use axum::body::{to_bytes, Body};
use axum::http::{Request, StatusCode};
use axum::Router;
use serde_json::Value;
use tower::ServiceExt;

fn service() -> Router {
    marrow::router(marrow::build_app().unwrap())
}

async fn body_json(res: axum::response::Response) -> Value {
    let bytes = to_bytes(res.into_body(), 1024 * 1024).await.unwrap();
    serde_json::from_slice(&bytes).unwrap()
}

async fn post_scrape(json_body: &str) -> (StatusCode, Value) {
    let req = Request::post("/v2/scrape")
        .header("content-type", "application/json")
        .body(Body::from(json_body.to_owned()))
        .unwrap();
    let res = service().oneshot(req).await.unwrap();
    let status = res.status();
    (status, body_json(res).await)
}

#[tokio::test]
async fn health_reports_marrow() {
    let req = Request::get("/health").body(Body::empty()).unwrap();
    let res = service().oneshot(req).await.unwrap();
    assert_eq!(res.status(), StatusCode::OK);
    assert_eq!(body_json(res).await["name"], "marrow");
}

#[tokio::test]
async fn malformed_json_is_a_client_error() {
    let req = Request::post("/v2/scrape")
        .header("content-type", "application/json")
        .body(Body::from("{not json"))
        .unwrap();
    let status = service().oneshot(req).await.unwrap().status();
    assert!(status.is_client_error(), "expected 4xx, got {status}");
}

#[tokio::test]
async fn invalid_url_is_rejected() {
    let (status, body) = post_scrape(r#"{"url":"not a url"}"#).await;
    assert_eq!(status, StatusCode::BAD_REQUEST);
    assert_eq!(body["success"], false);
}

#[tokio::test]
async fn loopback_is_refused() {
    let (status, body) = post_scrape(r#"{"url":"http://127.0.0.1:1234/"}"#).await;
    assert_eq!(status, StatusCode::FORBIDDEN);
    assert_eq!(body["success"], false);
}

#[tokio::test]
async fn file_scheme_is_refused() {
    let (status, body) = post_scrape(r#"{"url":"file:///etc/passwd"}"#).await;
    assert_eq!(status, StatusCode::FORBIDDEN);
    assert_eq!(body["success"], false);
}

#[tokio::test]
async fn cloud_metadata_is_refused() {
    let (status, body) = post_scrape(r#"{"url":"http://169.254.169.254/latest/meta-data/"}"#).await;
    assert_eq!(status, StatusCode::FORBIDDEN);
    assert_eq!(body["success"], false);
}

#[tokio::test]
async fn unknown_route_is_404() {
    let req = Request::get("/nope").body(Body::empty()).unwrap();
    let res = service().oneshot(req).await.unwrap();
    assert_eq!(res.status(), StatusCode::NOT_FOUND);
}

/// Needs network: `cargo test -- --ignored`.
#[tokio::test]
#[ignore = "fetches a public page; run with `cargo test -- --ignored`"]
async fn live_scrape_returns_markdown() {
    let app = marrow::build_app().unwrap();
    let v = marrow::scrape(&app, "https://example.com/", true, None)
        .await
        .unwrap();
    assert!(v["success"].as_bool().unwrap_or(false));
    let markdown = v["data"]["markdown"].as_str().unwrap_or("");
    assert!(!markdown.trim().is_empty(), "empty markdown: {v}");
}
