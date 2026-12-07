"""Fetch provider image output once, without credentials, proxies or DNS rebinding."""

from __future__ import annotations

import ipaddress
import socket
import time
from contextlib import closing

import httpx

from productflow_backend.infrastructure.provider_transport import require_real_transport_disabled_in_verification

MAX_IMAGE_BYTES = 25 * 1024 * 1024
DOWNLOAD_TIMEOUT_SECONDS = 30.0
IPV6_TRANSLATION_NETWORKS = tuple(ipaddress.ip_network(value) for value in (
    "64:ff9b::/96", "64:ff9b:1::/48", "2002::/16", "2001::/32",
))


def output_transport() -> httpx.BaseTransport:
    require_real_transport_disabled_in_verification()
    return httpx.HTTPTransport(retries=0, trust_env=False)


def public_image_url(value: str) -> tuple[httpx.URL, str]:
    url = httpx.URL(value)
    if (url.scheme not in {"https", "http"} or not url.host or url.userinfo or url.fragment
            or url.port not in {None, 80 if url.scheme == "http" else 443}):
        raise ValueError("image_url_not_public_http")
    addresses = socket.getaddrinfo(url.host, url.port or (443 if url.scheme == "https" else 80),
                                   type=socket.SOCK_STREAM)
    if not addresses:
        raise ValueError("image_url_dns_empty")
    ips = [ipaddress.ip_address(address[4][0]) for address in addresses]
    if any(not ip.is_global or ip.is_multicast or getattr(ip, "ipv4_mapped", None) is not None
           or any(ip in network for network in IPV6_TRANSLATION_NETWORKS) for ip in ips):
        raise ValueError("image_url_address_not_public")
    # Connect to the validated address itself. HTTP Host and TLS SNI/certificate
    # verification still use the original hostname; no second DNS resolution.
    return url.copy_with(host=str(ips[0])), url.raw_host.decode("ascii")


def download_image(value: str) -> bytes:
    started = time.monotonic()
    url, hostname = public_image_url(value)
    remaining = DOWNLOAD_TIMEOUT_SECONDS - (time.monotonic() - started)
    if remaining <= 0:
        raise TimeoutError("image_download_deadline")
    request = httpx.Request(
        "GET", url, headers={"Host": f"[{hostname}]" if ":" in hostname else hostname,
                           "Accept": "image/*", "Accept-Encoding": "identity"},
        extensions={"sni_hostname": hostname,
                    "timeout": httpx.Timeout(remaining, connect=min(10.0, remaining)).as_dict()},
    )
    # The public transport API avoids httpx.Client's INFO log of signed URL
    # query strings. It sends exactly once and cannot follow redirects.
    with output_transport() as transport, closing(transport.handle_request(request)) as response:
        if response.status_code != 200:
            raise ValueError(f"image_download_http_status_{response.status_code}")
        if response.headers.get("content-encoding", "identity").lower() != "identity":
            raise ValueError("image_download_encoded_body")
        length = response.headers.get("content-length")
        if length is not None and int(length) > MAX_IMAGE_BYTES:
            raise ValueError("image_output_too_large")
        output = bytearray()
        for chunk in response.iter_bytes():
            if time.monotonic() - started > DOWNLOAD_TIMEOUT_SECONDS:
                raise TimeoutError("image_download_deadline")
            output.extend(chunk)
            if len(output) > MAX_IMAGE_BYTES:
                raise ValueError("image_output_too_large")
        return bytes(output)
