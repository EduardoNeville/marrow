mod extract;
mod fetch;
mod guard;
mod render;

use std::net::SocketAddr;
use std::path::PathBuf;
use std::sync::Arc;

use anyhow::{bail, Context, Result};
use axum::http::StatusCode;
use axum::response::{IntoResponse, Response};
use axum::routing::{get, post};
use axum::{extract::State, Json, Router};
use serde::Deserialize;
use serde_json::{json, Value};
use tokio::sync::Semaphore;
use url::Url;

/// Same floor pi-web-access uses for "this extraction is incomplete".
const MIN_USEFUL_CONTENT: usize = 500;

struct App {
    client: reqwest::Client,
    chrome: Option<PathBuf>,
    /// One browser at a time: Chrome is ~200 MB and renders are rare.
    render_gate: Arc<Semaphore>,
}

#[derive(Deserialize)]
struct ScrapeRequest {
    url: String,
    #[serde(default)]
    formats: Option<Vec<String>>,
    #[serde(default, rename = "onlyMainContent")]
    only_main_content: Option<bool>,
}

#[tokio::main]
async fn main() -> Result<()> {
    let args: Vec<String> = std::env::args().skip(1).collect();
    match args.first().map(String::as_str) {
        None | Some("serve") => serve(&args[1..]).await,
        Some("scrape") => cli_scrape(&args[1..]).await,
        Some("--version") | Some("-V") => {
            println!("marrow {}", env!("CARGO_PKG_VERSION"));
            Ok(())
        }
        Some("--help") | Some("-h") | Some("help") => {
            print_help();
            Ok(())
        }
        Some(other) => {
            print_help();
            bail!("unknown command: {other}")
        }
    }
}

fn print_help() {
    eprintln!(
        "marrow {} — local page reader

  marrow serve [--port N]        Firecrawl-shaped scrape API on 127.0.0.1 (default 3002)
  marrow scrape <url> [--full]   Print one page as markdown
  marrow scrape <url> --json     Print the full JSON envelope

Environment:
  MARROW_CHROME   Chromium binary to render JavaScript pages with
  MARROW_PORT     Default port for serve (3002)",
        env!("CARGO_PKG_VERSION")
    );
}

fn flag_value<'a>(args: &'a [String], name: &str) -> Option<&'a str> {
    args.iter()
        .position(|a| a == name)
        .and_then(|i| args.get(i + 1))
        .map(String::as_str)
}

fn build_app() -> Result<Arc<App>> {
    Ok(Arc::new(App {
        client: fetch::client()?,
        chrome: render::find_chrome(),
        render_gate: Arc::new(Semaphore::new(1)),
    }))
}

async fn serve(args: &[String]) -> Result<()> {
    let port = flag_value(args, "--port")
        .map(str::parse::<u16>)
        .transpose()
        .context("--port must be a number")?
        .or_else(|| std::env::var("MARROW_PORT").ok().and_then(|v| v.parse().ok()))
        .unwrap_or(3002);
    let app = build_app()?;
    let router = Router::new()
        .route("/health", get(health))
        .route("/v2/scrape", post(handle_scrape))
        .with_state(app.clone());
    let addr: SocketAddr = format!("127.0.0.1:{port}").parse()?;
    let listener = tokio::net::TcpListener::bind(addr)
        .await
        .with_context(|| format!("cannot bind {addr}"))?;
    eprintln!(
        "marrow {} on http://{addr} (chrome: {})",
        env!("CARGO_PKG_VERSION"),
        match &app.chrome {
            Some(p) => p.display().to_string(),
            None => "none, JavaScript pages stay unrendered".into(),
        }
    );
    axum::serve(listener, router)
        .with_graceful_shutdown(async {
            let _ = tokio::signal::ctrl_c().await;
        })
        .await?;
    Ok(())
}

async fn health(State(app): State<Arc<App>>) -> Json<Value> {
    Json(json!({
        "ok": true,
        "name": "marrow",
        "version": env!("CARGO_PKG_VERSION"),
        "chrome": app.chrome.as_ref().map(|p| p.display().to_string()),
    }))
}

async fn handle_scrape(
    State(app): State<Arc<App>>,
    Json(req): Json<ScrapeRequest>,
) -> Response {
    let only_main = req.only_main_content.unwrap_or(true);
    match scrape(&app, &req.url, only_main, req.formats.as_deref()).await {
        Ok(v) => {
            let d = &v["data"];
            eprintln!(
                "scrape {} → {} ({} chars{})",
                d["metadata"]["sourceURL"].as_str().unwrap_or(&req.url),
                d["metadata"]["engine"].as_str().unwrap_or("?"),
                d["markdown"].as_str().map(str::len).unwrap_or(0),
                d["warning"].as_str().map(|w| format!(", {w}")).unwrap_or_default()
            );
            (StatusCode::OK, Json(v)).into_response()
        }
        Err((status, message)) => (
            status,
            Json(json!({ "success": false, "error": message })),
        )
            .into_response(),
    }
}

async fn cli_scrape(args: &[String]) -> Result<()> {
    let url = args
        .iter()
        .find(|a| !a.starts_with("--"))
        .context("usage: marrow scrape <url>")?;
    let app = build_app()?;
    let formats = vec!["markdown".to_string(), "html".to_string()];
    match scrape(&app, url, !args.iter().any(|a| a == "--full"), Some(&formats)).await {
        Ok(v) => {
            if args.iter().any(|a| a == "--json") {
                println!("{}", serde_json::to_string_pretty(&v)?);
            } else {
                let md = v["data"]["markdown"].as_str().unwrap_or("");
                print!("{md}");
                if let Some(w) = v["data"]["warning"].as_str() {
                    eprintln!("marrow: {w}");
                }
                if !md.ends_with('\n') {
                    println!();
                }
            }
            Ok(())
        }
        Err((status, message)) => bail!("{status}: {message}"),
    }
}

/// Shared by the API and the CLI. Returns the Firecrawl-shaped envelope pi's
/// provider already knows how to read.
async fn scrape(
    app: &App,
    raw_url: &str,
    only_main_content: bool,
    formats: Option<&[String]>,
) -> std::result::Result<Value, (StatusCode, String)> {
    let bad = |status: StatusCode, msg: String| (status, msg);
    let url = Url::parse(raw_url).map_err(|e| bad(StatusCode::BAD_REQUEST, format!("invalid url: {e}")))?;
    guard::check(&url)
        .await
        .map_err(|e| bad(StatusCode::FORBIDDEN, e.to_string()))?;
    let fetched = fetch::get(&app.client, &url)
        .await
        .map_err(|e| bad(StatusCode::BAD_GATEWAY, format!("{e:#}")))?;
    if !fetch::is_html(&fetched.content_type) {
        return Err(bad(
            StatusCode::UNSUPPORTED_MEDIA_TYPE,
            format!(
                "content-type '{}' is not html; marrow does not parse files",
                fetched.content_type
            ),
        ));
    }
    let mut page = extract::extract(&fetched.body, fetched.url.as_str(), only_main_content)
        .map_err(|e| bad(StatusCode::INTERNAL_SERVER_ERROR, format!("{e:#}")))?;
    let mut engine = "marrow-fetch";
    let mut warning: Option<String> = None;

    // Rerender only when the static pass looks thin and the page actually ships
    // script; a 300-character static note is finished, not broken.
    if page.markdown.len() < MIN_USEFUL_CONTENT && fetched.body.contains("<script") {
        if let Some(chrome) = &app.chrome {
            let _permit = app.render_gate.acquire().await;
            match render::render(fetched.url.as_str(), chrome).await {
                Ok(html) => match extract::extract(&html, fetched.url.as_str(), only_main_content) {
                    Ok(rendered) if rendered.markdown.len() > page.markdown.len() => {
                        page = rendered;
                        engine = "marrow-render";
                    }
                    Ok(_) => {}
                    Err(e) => warning = Some(format!("render extraction failed: {e:#}")),
                },
                Err(e) => warning = Some(format!("render failed: {e:#}")),
            }
        } else {
            warning = Some("page looks JavaScript-driven and no Chrome was found".into());
        }
    }
    if page.markdown.len() < MIN_USEFUL_CONTENT && warning.is_none() {
        warning = Some(if engine == "marrow-render" {
            "rendered in Chrome, but the page still has little text (app UI or consent wall?)".into()
        } else {
            "extracted content is short; the page may need JavaScript or login".into()
        });
    }

    let want_html = formats
        .map(|f| f.iter().any(|x| x == "html" || x == "rawHtml"))
        .unwrap_or(false);
    let mut data = json!({
        "markdown": page.markdown,
        "metadata": {
            "title": page.title,
            "sourceURL": fetched.url.as_str(),
            "statusCode": fetched.status,
            "contentType": fetched.content_type,
            "engine": engine,
            "wordCount": page.words,
            "excerpt": page.excerpt,
            "byline": page.byline,
        }
    });
    if let Some(w) = warning {
        data["warning"] = Value::String(w);
    }
    if want_html {
        data["html"] = Value::String(fetched.body);
    }
    Ok(json!({ "success": true, "data": data }))
}
