"""Keep server-side fetches on the public internet.

A service that fetches any URL it is sent can be pointed at its own network: localhost, the cloud provider's
metadata address, or private ranges inside the host (server-side request forgery). Every request, including each
redirect hop, is checked here before it is sent:
  * scheme must be http or https, and the port 80 or 443 (or none);
  * every address the host name resolves to must be a public (global) IP.

Known limit: the name is resolved again when the connection opens, so a DNS server that answers differently the
second time (DNS rebinding) is not stopped. That needs connection-level pinning; acceptable for this service, which
returns only derived signals, never the fetched bytes.
"""
from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlsplit

from requests.adapters import HTTPAdapter


class UnsafeURL(ValueError):
    pass


def check_url(url: str) -> None:
    """Raise UnsafeURL unless the URL points at a public host over http(s) on a standard port."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise UnsafeURL(f"scheme not allowed: {parts.scheme or 'none'}")
    host = parts.hostname
    if not host:
        raise UnsafeURL("no host")
    try:
        port = parts.port
    except ValueError:
        raise UnsafeURL("bad port") from None
    if port not in (None, 80, 443):
        raise UnsafeURL(f"port not allowed: {port}")
    if parts.username or parts.password:
        raise UnsafeURL("credentials in URL not allowed")
    try:
        infos = socket.getaddrinfo(host, port or 443, proto=socket.IPPROTO_TCP)
    except socket.gaierror:
        raise UnsafeURL(f"host does not resolve: {host}") from None
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if not ip.is_global or ip.is_multicast:
            raise UnsafeURL(f"host resolves to a non-public address: {host}")


class GuardedAdapter(HTTPAdapter):
    """HTTPAdapter that checks each outgoing request (redirects are sent through here too)."""

    def send(self, request, *args, **kwargs):
        check_url(request.url)
        return super().send(request, *args, **kwargs)
