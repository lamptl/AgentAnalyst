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


class UnapprovedOriginError(PermissionError):
    """A navigation may be retried only after explicit approval of this origin."""

    def __init__(self, target: str) -> None:
        self.origin = target
        super().__init__(
            f"Navigation to an unapproved origin was blocked: {target}. "
            "If this is your trusted sign-in provider, add that origin to auth.allowed_origins "
            "(scraper) or auth_allowed_origins (analyst scrape task)."
        )


class AuthenticatedResourceOriginError(UnapprovedOriginError):
    def __init__(self, target: str) -> None:
        self.origin = target
        PermissionError.__init__(self,
            f"Authenticated application API origin requires approval: {target}. "
            "Approve this exact origin only if it is trusted by the source application, "
            "or configure auth.allowed_origins before retrying.")


class NavigationPolicy:
    def __init__(self, seeds: Iterable[str], auth_origins: Iterable[str] = (), allowed_networks: Iterable[str] = (), auto_approve: bool = False) -> None:
        self.origins: Set[str] = {origin(str(url)) for url in [*seeds, *auth_origins]}
        # Permit the usual same-host HTTP -> HTTPS upgrade, never the downgrade.
        self.origins.update(value.replace("http://", "https://").rsplit(":", 1)[0] + ":443"
                            for value in list(self.origins) if value.startswith("http://") and value.endswith(":80"))
        self.networks = [ipaddress.ip_network(value) for value in allowed_networks]
        self.violations: List[str] = []
        self.auto_approve = auto_approve
        # Application-generated auth may follow the browser. Configured headers are origin-bound.
        self.extra_header_origins = set(self.origins)

    def check_origin(self, url: str, top_level: bool = True) -> str:
        target = origin(url)
        if top_level and target not in self.origins and not self.auto_approve:
            raise UnapprovedOriginError(target)
        return target

    def credentials_allowed(self, url: str) -> bool:
        return self.check_origin(url, top_level=False) in self.origins

    def extra_headers_allowed(self, url: str) -> bool:
        return origin(url) in self.extra_header_origins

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
        if self.auto_approve:
            self.origins.add(origin(url))
