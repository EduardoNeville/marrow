use std::net::SocketAddr;

use anyhow::{bail, Context, Result};
use marrow::{build_app, router, scrape};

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

async fn serve(args: &[String]) -> Result<()> {
    let port = flag_value(args, "--port")
        .map(str::parse::<u16>)
        .transpose()
        .context("--port must be a number")?
        .or_else(|| {
            std::env::var("MARROW_PORT")
                .ok()
                .and_then(|v| v.parse().ok())
        })
        .unwrap_or(3002);
    let app = build_app()?;
    let addr: SocketAddr = format!("127.0.0.1:{port}").parse()?;
    let listener = tokio::net::TcpListener::bind(addr)
        .await
        .with_context(|| format!("cannot bind {addr}"))?;
    eprintln!(
        "marrow {} on http://{addr} (chrome: {})",
        env!("CARGO_PKG_VERSION"),
        match app.chrome() {
            Some(p) => p.display().to_string(),
            None => "none, JavaScript pages stay unrendered".into(),
        }
    );
    axum::serve(listener, router(app))
        .with_graceful_shutdown(async {
            let _ = tokio::signal::ctrl_c().await;
        })
        .await?;
    Ok(())
}

async fn cli_scrape(args: &[String]) -> Result<()> {
    let url = args
        .iter()
        .find(|a| !a.starts_with("--"))
        .context("usage: marrow scrape <url>")?;
    let app = build_app()?;
    let formats = vec!["markdown".to_string(), "html".to_string()];
    match scrape(
        &app,
        url,
        !args.iter().any(|a| a == "--full"),
        Some(&formats),
    )
    .await
    {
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
