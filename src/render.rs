use anyhow::{bail, Context, Result};
use chromiumoxide::browser::{Browser, BrowserConfig};
use futures_util::StreamExt;
use std::path::{Path, PathBuf};
use std::time::Duration;
use url::Url;

const SETTLE: Duration = Duration::from_millis(600);
const LAUNCH_TIMEOUT: Duration = Duration::from_secs(25);

/// Reuse a Chromium that is already on the machine. `MARROW_CHROME` wins, then
/// the usual install paths, then agent-browser's Playwright bundle (the only
/// one not on PATH).
pub fn find_chrome() -> Option<PathBuf> {
    if let Some(p) = std::env::var_os("MARROW_CHROME").map(PathBuf::from) {
        if p.is_file() {
            return Some(p);
        }
    }
    for p in [
        "/usr/bin/google-chrome",
        "/usr/bin/google-chrome-stable",
        "/usr/bin/chromium",
        "/usr/bin/chromium-browser",
        "/snap/bin/chromium",
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
    ] {
        let p = PathBuf::from(p);
        if p.is_file() {
            return Some(p);
        }
    }
    let cache = std::env::var_os("XDG_CACHE_HOME")
        .map(PathBuf::from)
        .or_else(|| std::env::var_os("HOME").map(|h| PathBuf::from(h).join(".cache")))?;
    let root = cache.join("ms-playwright");
    let mut best: Option<(u64, PathBuf)> = None;
    for entry in std::fs::read_dir(&root).ok()?.flatten() {
        let name = entry.file_name().to_string_lossy().to_string();
        let Some(rev) = name.strip_prefix("chromium-") else {
            continue;
        };
        let Ok(rev) = rev.parse::<u64>() else {
            continue;
        };
        for rel in [
            "chrome-linux64/chrome",
            "chrome-linux/chrome",
            "chrome-mac/Chromium.app/Contents/MacOS/Chromium",
        ] {
            let candidate = entry.path().join(rel);
            if candidate.is_file() && best.as_ref().is_none_or(|(r, _)| rev > *r) {
                best = Some((rev, candidate));
            }
        }
    }
    best.map(|(_, p)| p)
}

pub async fn render(url: &str, chrome: &Path) -> Result<String> {
    if !matches!(
        Url::parse(url).map(|u| u.scheme().to_string()).as_deref(),
        Ok("http") | Ok("https")
    ) {
        bail!("refusing to render non-http url");
    }
    let config = BrowserConfig::builder()
        .chrome_executable(chrome)
        // A throwaway profile per browser, same posture as an ephemeral session.
        .arg("--disable-dev-shm-usage")
        .arg("--hide-scrollbars")
        .build()
        .map_err(|e| anyhow::anyhow!(e))?;
    let (mut browser, mut handler) = tokio::time::timeout(LAUNCH_TIMEOUT, Browser::launch(config))
        .await
        .context("chrome launch timed out")?
        .context("chrome did not start")?;
    let pump = tokio::spawn(async move {
        while let Some(event) = handler.next().await {
            if event.is_err() {
                break;
            }
        }
    });
    let html = tokio::time::timeout(LAUNCH_TIMEOUT, async {
        let page = browser.new_page(url).await?;
        page.wait_for_navigation().await?;
        // SPA content lands after the load event; there is no signal that
        // covers every framework, so give the paint a moment.
        tokio::time::sleep(SETTLE).await;
        page.content().await
    })
    .await
    .context("page render timed out")?
    .context("page render failed")?;
    let _ = browser.close().await;
    pump.abort();
    Ok(html)
}
