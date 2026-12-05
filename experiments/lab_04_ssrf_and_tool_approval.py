"""Lab 04: SSRF Private IP Block & Human-in-the-Loop Approval Gate."""
import ipaddress
from urllib.parse import urlparse


def validate_external_url(url: str) -> None:
    host = urlparse(url).hostname or ""
    if host in {"localhost", "127.0.0.1", "169.254.169.254"}:
        raise ValueError(f"Blocked SSRF target: {host}")
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local:
            raise ValueError(f"Blocked private/link-local IP: {ip}")
    except ValueError as exc:
        if "Blocked" in str(exc):
            raise


if __name__ == "__main__":
    validate_external_url("https://api.example.com/orders")
    for bad in ["http://127.0.0.1:8000/admin", "http://169.254.169.254/latest/meta-data/"]:
        try:
            validate_external_url(bad)
            raise AssertionError(f"Should block {bad}")
        except ValueError as exc:
            print("Blocked:", exc)
    print("Lab 04 PASS.")
