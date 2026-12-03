use std::net::IpAddr;

use url::{Host, Url};

/// Why a URL was refused. Kept separate from anyhow so callers can answer 4xx
/// without string matching.
#[derive(Debug)]
pub struct Refused(pub String);

impl std::fmt::Display for Refused {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "{}", self.0)
    }
}

impl std::error::Error for Refused {}

pub fn blocked(ip: IpAddr) -> bool {
    let ip = match ip {
        IpAddr::V6(v6) => match v6.to_ipv4_mapped() {
            Some(v4) => IpAddr::V4(v4),
            None => IpAddr::V6(v6),
        },
        v4 => v4,
    };
    match ip {
        IpAddr::V4(v4) => {
            let o = v4.octets();
            v4.is_unspecified()
                || v4.is_loopback()
                || v4.is_private()
                || v4.is_link_local()
                || v4.is_broadcast()
                || v4.is_multicast()
                || o[0] == 0
                // 100.64.0.0/10 carrier NAT
                || (o[0] == 100 && (64..128).contains(&o[1]))
                // 198.18.0.0/15 benchmarking, 192.0.0.0/24 IETF
                || (o[0] == 198 && (o[1] == 18 || o[1] == 19))
                || (o[0] == 192 && o[1] == 0 && o[2] == 0)
        }
        IpAddr::V6(v6) => {
            v6.is_unspecified()
                || v6.is_loopback()
                || v6.is_multicast()
                // fc00::/7 unique local, fe80::/10 link local
                || (v6.segments()[0] & 0xfe00) == 0xfc00
                || (v6.segments()[0] & 0xffc0) == 0xfe80
        }
    }
}

/// Reject non-http(s) schemes and hosts that resolve to private space.
///
/// This runs on every hop of a redirect chain, because a public host can
/// bounce to `http://169.254.169.254/`. It cannot stop DNS rebinding between
/// this check and the connection: `shortcut: TOCTOU on DNS, only matters for a
/// hostile server, add a resolved-IP-connecting client if that changes`.
pub async fn check(url: &Url) -> Result<(), Refused> {
    match url.scheme() {
        "http" | "https" => {}
        other => return Err(Refused(format!("unsupported scheme: {other}"))),
    }
    match url.host() {
        Some(Host::Ipv4(ip)) => {
            if blocked(IpAddr::V4(ip)) {
                return Err(Refused(format!("refusing private address: {ip}")));
            }
            Ok(())
        }
        Some(Host::Ipv6(ip)) => {
            if blocked(IpAddr::V6(ip)) {
                return Err(Refused(format!("refusing private address: {ip}")));
            }
            Ok(())
        }
        Some(Host::Domain(host)) => {
            let port = url.port_or_known_default().unwrap_or(80);
            let addrs: Vec<IpAddr> = tokio::net::lookup_host((host, port))
                .await
                .map_err(|e| Refused(format!("cannot resolve {host}: {e}")))?
                .map(|sa| sa.ip())
                .collect();
            if addrs.is_empty() {
                return Err(Refused(format!("cannot resolve {host}")));
            }
            if let Some(ip) = addrs.iter().find(|ip| blocked(**ip)) {
                return Err(Refused(format!("refusing {host}: resolves to {ip}")));
            }
            Ok(())
        }
        None => Err(Refused("url has no host".into())),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn blocks_private_and_special_ranges() {
        for ip in [
            "127.0.0.1",
            "0.0.0.0",
            "10.1.2.3",
            "172.16.0.1",
            "192.168.1.1",
            "169.254.169.254", // cloud metadata
            "100.64.0.1",
            "::1",
            "fe80::1",
            "fc00::1",
            "::ffff:127.0.0.1",
        ] {
            assert!(blocked(ip.parse().unwrap()), "{ip} should be blocked");
        }
    }

    #[test]
    fn allows_public_addresses() {
        for ip in ["1.1.1.1", "8.8.8.8", "2606:4700:4700::1111"] {
            assert!(!blocked(ip.parse().unwrap()), "{ip} should be allowed");
        }
    }

    #[tokio::test]
    async fn refuses_non_http_scheme() {
        let url = Url::parse("file:///etc/passwd").unwrap();
        assert!(check(&url).await.is_err());
    }
}
