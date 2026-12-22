import ipaddress

from fastapi import HTTPException, Request, status

TrustedNetwork = ipaddress.IPv4Network | ipaddress.IPv6Network


def _is_trusted_proxy(
    address: ipaddress.IPv4Address | ipaddress.IPv6Address,
    networks: tuple[TrustedNetwork, ...],
) -> bool:
    return any(
        address.version == network.version and address in network
        for network in networks
    )


def _raise_unable_to_determine_client_address() -> None:
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Unable to determine client address",
    )


def _parse_trusted_proxy_networks(
    trusted_proxy_ips: str,
) -> tuple[TrustedNetwork, ...]:
    if not trusted_proxy_ips.strip():
        return ()

    entries = [entry.strip() for entry in trusted_proxy_ips.split(",")]
    if any(not entry for entry in entries):
        raise ValueError("Trusted proxy configuration contains an empty entry")

    return tuple(ipaddress.ip_network(entry, strict=True) for entry in entries)


def resolve_client_ip(request: Request, trusted_proxy_ips: str) -> str:
    """Resolve the client IP without trusting headers from untrusted peers."""
    if request.client is None:
        _raise_unable_to_determine_client_address()

    try:
        peer_ip = ipaddress.ip_address(request.client.host)
    except ValueError:
        _raise_unable_to_determine_client_address()

    try:
        trusted_networks = _parse_trusted_proxy_networks(trusted_proxy_ips)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Trusted proxy configuration is invalid",
        ) from None

    if not _is_trusted_proxy(peer_ip, trusted_networks):
        return peer_ip.compressed

    forwarded_headers = request.headers.getlist("x-forwarded-for")
    if not forwarded_headers or not any(header.strip() for header in forwarded_headers):
        return peer_ip.compressed

    forwarded_hops = [
        hop.strip() for header in forwarded_headers for hop in header.split(",")
    ]
    if any(not hop for hop in forwarded_hops):
        _raise_unable_to_determine_client_address()

    try:
        forwarded_ips = [ipaddress.ip_address(hop) for hop in forwarded_hops]
    except ValueError:
        _raise_unable_to_determine_client_address()

    for forwarded_ip in reversed(forwarded_ips):
        if not _is_trusted_proxy(forwarded_ip, trusted_networks):
            return forwarded_ip.compressed

    _raise_unable_to_determine_client_address()
