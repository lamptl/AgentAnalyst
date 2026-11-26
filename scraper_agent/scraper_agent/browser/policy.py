"""Outbound policy checked before navigation and before every Chromium HTTP request."""
from __future__ import annotations

import asyncio
import ipaddress
import socket
from typing import Iterable, List, Set
from urllib.parse import urlsplit


def origin(url: str) -> str:
    parsed = urlsplit(url)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
        raise PermissionError("Only HTTP(S) URLs without embedded credentials are permitted.")
    host = parsed.hostname.encode("idna").decode().lower()
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    return f"{parsed.scheme.lower()}://{host}:{port}"


class NavigationPolicy:
    def __init__(self, seeds: Iterable[str], auth_origins: Iterable[str] = (), allowed_networks: Iterable[str] = ()) -> None:
        self.origins: Set[str] = {origin(str(url)) for url in [*seeds, *auth_origins]}
        # Permit the usual same-host HTTP -> HTTPS upgrade, never the downgrade.
        self.origins.update(value.replace("http://", "https://").rsplit(":", 1)[0] + ":443"
                            for value in list(self.origins) if value.startswith("http://") and value.endswith(":80"))
        self.networks = [ipaddress.ip_network(value) for value in allowed_networks]
        self.violations: List[str] = []

    def check_origin(self, url: str, top_level: bool = True) -> str:
        target = origin(url)
        if top_level and target not in self.origins:
            raise PermissionError("Navigation to an unapproved origin was blocked.")
        return target

    def credentials_allowed(self, url: str) -> bool:
        return self.check_origin(url, top_level=False) in self.origins

    async def validate(self, url: str, top_level: bool = True) -> None:
        self.check_origin(url, top_level)
        parsed = urlsplit(url)
        host = parsed.hostname
        try:
            addresses = [ipaddress.ip_address(host)]
        except ValueError:
            try:
                records = await asyncio.get_running_loop().getaddrinfo(host, parsed.port or 443, type=socket.SOCK_STREAM)
                addresses = [ipaddress.ip_address(record[4][0]) for record in records]
            except OSError as exc:
                raise PermissionError("Destination could not be safely resolved.") from exc
        if not addresses or any(not address.is_global and not any(address in net for net in self.networks if address.version == net.version)
                                for address in addresses):
            raise PermissionError("Private, loopback, link-local and reserved destinations are blocked by network policy.")
