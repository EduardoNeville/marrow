use anyhow::{Context, Result};
use dom_smoothie::Readability;
use htmd::HtmlToMarkdown;

pub struct Extraction {
    pub title: String,
    pub markdown: String,
    pub excerpt: Option<String>,
    pub byline: Option<String>,
    pub words: usize,
}

fn converter() -> HtmlToMarkdown {
    HtmlToMarkdown::builder()
        .skip_tags(vec!["script", "style", "noscript", "template", "svg"])
        .build()
}

pub fn extract(html: &str, base: &str, only_main_content: bool) -> Result<Extraction> {
    let conv = converter();
    if only_main_content {
        // dom_smoothie is a port of Mozilla Readability. Its parse() walks from
        // strict to raw, so it can salvage pages that are mostly app shell.
        if let Ok(mut reader) = Readability::new(html, Some(base), None) {
            if let Ok(article) = reader.parse() {
                let markdown = conv
                    .convert(article.content.as_ref())
                    .context("markdown conversion failed")?;
                return Ok(Extraction {
                    title: article.title.clone(),
                    excerpt: article.excerpt.clone(),
                    byline: article.byline.clone(),
                    words: article.text_content.split_whitespace().count(),
                    markdown,
                });
            }
        }
    }
    let title = url::Url::parse(base)
        .ok()
        .and_then(|u| u.host_str().map(str::to_string))
        .unwrap_or_default();
    Ok(Extraction {
        title,
        markdown: conv.convert(html).context("markdown conversion failed")?,
        excerpt: None,
        byline: None,
        words: 0,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    const ARTICLE: &str = r#"<html><head><title>Signals</title></head><body>
      <nav><a href="/">Home</a><a href="/docs">Docs</a></nav>
      <article><h1>What are signals</h1>
      <p>A signal is a wrapper around a value that notifies interested consumers when that
      value changes. Signals can contain any value, from primitives to complex data
      structures. You read a signal's value by calling its getter function, which allows
      Angular to track where the signal is used. Signals may be either writable or
      read-only, and computed signals derive their value from other signals.</p>
      <pre><code class="language-ts">const count = signal(0);</code></pre></article>
      <footer>footer junk that readability should drop</footer></body></html>"#;

    #[test]
    fn readable_article_becomes_markdown() {
        let ex = extract(ARTICLE, "https://angular.dev/guide/signals", true).unwrap();
        assert!(
            ex.markdown.contains("# What are signals"),
            "{}",
            ex.markdown
        );
        assert!(ex.markdown.contains("const count = signal(0)"));
        assert!(!ex.markdown.contains("footer junk"), "{}", ex.markdown);
    }

    #[test]
    fn full_document_mode_keeps_navigation() {
        let ex = extract(ARTICLE, "https://angular.dev/guide/signals", false).unwrap();
        assert!(ex.markdown.contains("Home"));
    }
}
