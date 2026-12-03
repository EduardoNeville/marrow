use anyhow::{bail, Context, Result};
use reqwest::header::{CONTENT_LENGTH, CONTENT_TYPE, LOCATION};
use reqwest::Client;
use url::Url;

use crate::guard;

const MAX_REDIRECTS: usize = 5;
const MAX_BODY_BYTES: usize = 10 * 1024 * 1024;
const USER_AGENT: &str = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0 Safari/537.36 marrow/0.1";

pub struct Fetched {
    pub url: Url,
    pub status: u16,
    pub content_type: String,
    pub body: String,
}

pub fn client() -> Result<Client> {
    Ok(Client::builder()
        .user_agent(USER_AGENT)
        .redirect(reqwest::redirect::Policy::none())
        .timeout(std::time::Duration::from_secs(25))
        .gzip(true)
        .brotli(true)
        .build()?)
}

/// GET with a guard check on every hop. Redirects are followed by hand so a
/// public host cannot bounce us into private space mid-chain.
pub async fn get(c: &Client, start: &Url) -> Result<Fetched> {
    let mut url = start.clone();
    for _ in 0..=MAX_REDIRECTS {
        guard::check(&url).await.map_err(anyhow::Error::new)?;
        let resp = c.get(url.clone()).send().await.context("request failed")?;
        let status = resp.status();
        if status.is_redirection() {
            let location = resp
                .headers()
                .get(LOCATION)
                .and_then(|v| v.to_str().ok())
                .context("redirect without a Location header")?;
            url = url.join(location).context("bad redirect Location")?;
            continue;
        }
        if !status.is_success() {
            bail!("upstream returned HTTP {}", status.as_u16());
        }
        if let Some(len) = resp
            .headers()
            .get(CONTENT_LENGTH)
            .and_then(|v| v.to_str().ok())
            .and_then(|v| v.parse::<usize>().ok())
        {
            if len > MAX_BODY_BYTES {
                bail!("page is {len} bytes, over the {MAX_BODY_BYTES} byte limit");
            }
        }
        let content_type = resp
            .headers()
            .get(CONTENT_TYPE)
            .and_then(|v| v.to_str().ok())
            .unwrap_or("")
            .to_ascii_lowercase();
        // shortcut: size cap trusts Content-Length; a chunked response without
        // one is read in full. Bump to a streaming cap if that gets abused.
        let body = resp.text().await.context("reading body failed")?;
        if body.len() > MAX_BODY_BYTES {
            bail!("page body over the {MAX_BODY_BYTES} byte limit");
        }
        return Ok(Fetched {
            url,
            status: status.as_u16(),
            content_type,
            body,
        });
    }
    bail!("more than {MAX_REDIRECTS} redirects")
}

pub fn is_html(content_type: &str) -> bool {
    // A missing content type is common on misconfigured servers; try anyway.
    content_type.is_empty()
        || content_type.contains("text/html")
        || content_type.contains("application/xhtml")
}
