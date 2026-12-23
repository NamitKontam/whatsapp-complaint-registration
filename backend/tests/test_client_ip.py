import pytest
from fastapi import HTTPException
from starlette.requests import Request

from app.core.client_ip import resolve_client_ip
from app.core.config import Settings


def _request(
    peer_ip: str | None,
    forwarded_for: list[str] | None = None,
) -> Request:
    headers = [(b"x-forwarded-for", value.encode()) for value in forwarded_for or []]
    return Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/",
            "headers": headers,
            "query_string": b"",
            "client": (peer_ip, 12345) if peer_ip is not None else None,
            "server": ("testserver", 80),
            "scheme": "http",
        }
    )


def _resolve(
    peer_ip: str | None,
    trusted_proxy_ips: str = "",
    forwarded_for: list[str] | None = None,
) -> str:
    return resolve_client_ip(
        _request(peer_ip, forwarded_for),
        trusted_proxy_ips,
    )


def test_direct_client_uses_peer_ip_when_no_proxies_are_trusted():
    assert (
        _resolve(
            "198.51.100.10",
            forwarded_for=["203.0.113.20"],
        )
        == "198.51.100.10"
    )


def test_forwarded_header_is_ignored_when_peer_is_untrusted():
    assert (
        _resolve(
            "198.51.100.10",
            trusted_proxy_ips="10.0.0.0/8",
            forwarded_for=["203.0.113.20"],
        )
        == "198.51.100.10"
    )


def test_real_ip_and_forwarded_headers_are_not_trusted():
    request = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/",
            "headers": [
                (b"x-real-ip", b"203.0.113.20"),
                (b"forwarded", b"for=203.0.113.30"),
            ],
            "query_string": b"",
            "client": ("10.0.0.2", 12345),
            "server": ("testserver", 80),
            "scheme": "http",
        }
    )

    assert resolve_client_ip(request, "10.0.0.0/8") == "10.0.0.2"


def test_single_trusted_proxy_resolves_one_forwarded_client_ip():
    assert (
        _resolve(
            "10.0.0.2",
            trusted_proxy_ips="10.0.0.2",
            forwarded_for=["203.0.113.20"],
        )
        == "203.0.113.20"
    )


def test_chain_skips_trusted_proxies_from_the_right():
    assert (
        _resolve(
            "10.0.0.3",
            trusted_proxy_ips="10.0.0.0/8",
            forwarded_for=["198.51.100.10, 10.0.0.1, 10.0.0.2"],
        )
        == "198.51.100.10"
    )


def test_chain_selects_first_untrusted_hop_from_the_right():
    assert (
        _resolve(
            "10.0.0.4",
            trusted_proxy_ips="10.0.0.0/8",
            forwarded_for=["198.51.100.10, 203.0.113.7, 10.0.0.1, 10.0.0.2"],
        )
        == "203.0.113.7"
    )


@pytest.mark.parametrize(
    ("peer_ip", "forwarded_ip", "trusted_proxy_ips", "expected"),
    [
        (
            "10.1.2.3",
            "198.51.100.8",
            "10.0.0.0/8",
            "198.51.100.8",
        ),
        (
            "2001:db8::2",
            "2001:db9::8",
            "2001:db8::/32",
            "2001:db9::8",
        ),
    ],
)
def test_resolves_ipv4_and_ipv6_addresses(
    peer_ip,
    forwarded_ip,
    trusted_proxy_ips,
    expected,
):
    assert (
        _resolve(
            peer_ip,
            trusted_proxy_ips=trusted_proxy_ips,
            forwarded_for=[forwarded_ip],
        )
        == expected
    )


@pytest.mark.parametrize("forwarded_for", [None, [""], ["  "]])
def test_missing_or_empty_forwarded_header_uses_trusted_peer(forwarded_for):
    assert (
        _resolve(
            "10.0.0.2",
            trusted_proxy_ips="10.0.0.0/8",
            forwarded_for=forwarded_for,
        )
        == "10.0.0.2"
    )


@pytest.mark.parametrize(
    "forwarded_for",
    [
        ["not-an-ip"],
        ["198.51.100.10, not-an-ip"],
        ["198.51.100.10,,203.0.113.7"],
        ["10.0.0.1, 10.0.0.2"],
    ],
)
def test_malformed_or_all_trusted_forwarded_chain_is_rejected(forwarded_for):
    with pytest.raises(HTTPException) as error:
        _resolve(
            "10.0.0.3",
            trusted_proxy_ips="10.0.0.0/8",
            forwarded_for=forwarded_for,
        )

    assert error.value.status_code == 400


def test_repeated_forwarded_headers_are_processed_as_one_chain():
    assert (
        _resolve(
            "10.0.0.3",
            trusted_proxy_ips="10.0.0.0/8",
            forwarded_for=["198.51.100.10", "10.0.0.2"],
        )
        == "198.51.100.10"
    )


@pytest.mark.parametrize("peer_ip", [None, "not-an-ip"])
def test_missing_or_invalid_socket_peer_is_rejected(peer_ip):
    with pytest.raises(HTTPException) as error:
        _resolve(
            peer_ip,
            trusted_proxy_ips="10.0.0.0/8",
            forwarded_for=["198.51.100.10"],
        )

    assert error.value.status_code == 400


def test_trusted_proxy_configuration_is_validated_and_defaults_to_empty():
    assert Settings(_env_file=None).trusted_proxy_ips == ""

    settings = Settings(
        _env_file=None,
        trusted_proxy_ips="10.0.0.1, 2001:db8::/32",
    )

    assert settings.trusted_proxy_ips == "10.0.0.1/32,2001:db8::/32"


@pytest.mark.parametrize(
    "trusted_proxy_ips",
    [
        "not-an-ip",
        "10.0.0.1,,10.0.0.2",
        "10.0.0.1, ",
        "10.0.0.1/24",
    ],
)
def test_invalid_trusted_proxy_configuration_is_rejected(trusted_proxy_ips):
    with pytest.raises(ValueError, match="TRUSTED_PROXY_IPS"):
        Settings(_env_file=None, trusted_proxy_ips=trusted_proxy_ips)
