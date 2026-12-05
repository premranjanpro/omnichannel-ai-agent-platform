import ipaddress
import socket
from urllib.parse import urlparse


class SSRFBlockedError(ValueError):
    """Raised when a target URL violates SSRF egress policy."""


BLOCKED_HOSTNAMES = {
    "localhost",
    "localhost.localdomain",
    "metadata.google.internal",
    "169.254.169.254",
}

TRUSTED_INTERNAL_SERVICES = {"business-api"}


def _is_disallowed_ip(ip_str: str) -> bool:
    ip = ipaddress.ip_address(ip_str)
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def validate_outbound_url(url: str, *, allow_private_network: bool = False) -> str:
    """Validate an outbound HTTP(S) URL against SSRF rules (ported from wacrm-app)."""
    parsed = urlparse(url.strip())
    if parsed.scheme not in {"http", "https"}:
        raise SSRFBlockedError(f"Unsupported URL scheme '{parsed.scheme}'. Only http/https allowed.")
    if not parsed.hostname:
        raise SSRFBlockedError("URL must include a valid hostname.")

    host = parsed.hostname.lower()
    if allow_private_network or host in TRUSTED_INTERNAL_SERVICES:
        return url

    if host in BLOCKED_HOSTNAMES or host.endswith(".local") or host.endswith(".internal"):
        raise SSRFBlockedError(f"Blocked internal/metadata host: '{host}'")

    # Direct IP literal check
    try:
        if _is_disallowed_ip(host):
            raise SSRFBlockedError(f"Blocked private/loopback/link-local IP: '{host}'")
        return url
    except ValueError:
        pass

    # Resolve DNS to defend against DNS rebinding to private IPs
    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80))
    except socket.gaierror as exc:
        raise SSRFBlockedError(f"Unable to resolve hostname '{host}'") from exc

    for info in infos:
        resolved_ip = info[4][0]
        if _is_disallowed_ip(resolved_ip):
            raise SSRFBlockedError(
                f"Hostname '{host}' resolved to disallowed IP '{resolved_ip}'"
            )

    return url
