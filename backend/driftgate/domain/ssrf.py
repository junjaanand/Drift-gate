import ipaddress
import socket
from urllib.parse import urlparse


class SSRFError(ValueError):
    """Raised when a target URL violates SSRF egress safety rules."""


DEMO_ALLOWLIST_HOSTS = {"consumer-demo", "vendor-sim"}


def _check_ip(ip_str: str, host: str) -> None:
    ip_obj = ipaddress.ip_address(ip_str)
    if (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    ):
        raise SSRFError(f"Blocked private/reserved destination IP {ip_str} for {host}")


def validate_outbound_url(
    url: str,
    *,
    demo_mode: bool = False,
    allowlist_hosts: set[str] | None = None,
) -> None:
    """Reject non-HTTPS (outside demo allowlist) and private/loopback/link-local/reserved IPs."""
    parsed = urlparse(url)
    if not parsed.scheme or not parsed.hostname:
        raise SSRFError(f"Invalid URL: {url!r}")

    host = parsed.hostname.lower()
    demo_allowed = allowlist_hosts if allowlist_hosts is not None else DEMO_ALLOWLIST_HOSTS

    if demo_mode and host in demo_allowed and parsed.scheme in {"http", "https"}:
        return

    if parsed.scheme != "https":
        raise SSRFError(f"Only HTTPS URLs are allowed in production: {url!r}")

    if allowlist_hosts is not None and host in allowlist_hosts:
        return

    # Direct IP literal check first
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        _check_ip(host, host)
        return

    try:
        addr_infos = socket.getaddrinfo(host, parsed.port or 443, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise SSRFError(f"Cannot resolve host {host!r}: {exc}") from exc

    for info in addr_infos:
        _check_ip(str(info[4][0]), host)
