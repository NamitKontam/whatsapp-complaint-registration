import asyncio
import io
from types import SimpleNamespace

import httpx
import pytest
from pydantic import SecretStr

from app.services.supabase_storage_service import (
    SupabaseStorageConfigurationError,
    SupabaseStorageConnectionError,
    SupabaseStorageError,
    SupabaseStorageHTTPError,
    SupabaseStorageService,
)


def make_settings(**overrides):
    values = {
        "supabase_url": "https://project-ref.supabase.co",
        "supabase_secret_key": SecretStr("test-server-secret"),
        "supabase_storage_bucket": "app-media",
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def make_transport(handler):
    return httpx.MockTransport(handler)


def test_successful_upload_uses_private_bucket_headers_and_no_upsert():
    requests = []

    async def handler(request):
        requests.append(request)
        return httpx.Response(
            200,
            json={"Key": "app-media/whatsapp/image.jpg"},
            request=request,
        )

    async def run():
        async with httpx.AsyncClient(transport=make_transport(handler)) as client:
            service = SupabaseStorageService(make_settings(), client=client)
            return await service.upload(
                "whatsapp/image.jpg",
                b"image bytes",
                content_type="image/jpeg",
            )

    result = asyncio.run(run())

    assert result.storage_key == "whatsapp/image.jpg"
    assert result.bucket == "app-media"
    request = requests[0]
    assert request.method == "POST"
    assert str(request.url) == (
        "https://project-ref.supabase.co/storage/v1/object/"
        "app-media/whatsapp/image.jpg"
    )
    assert request.headers["apikey"] == "test-server-secret"
    assert request.headers["Authorization"] == "Bearer test-server-secret"
    assert request.headers["Content-Type"] == "image/jpeg"
    assert request.headers["x-upsert"] == "false"


def test_upload_accepts_file_like_content():
    async def handler(request):
        assert await request.aread() == b"streamed bytes"
        return httpx.Response(200, request=request)

    async def run():
        async with httpx.AsyncClient(transport=make_transport(handler)) as client:
            service = SupabaseStorageService(make_settings(), client=client)
            await service.upload(
                "worker/evidence/photo.png",
                io.BytesIO(b"streamed bytes"),
                content_type="image/png",
            )

    asyncio.run(run())


def test_successful_download_returns_exact_bytes():
    async def handler(request):
        assert request.method == "GET"
        assert str(request.url) == (
            "https://project-ref.supabase.co/storage/v1/object/authenticated/"
            "app-media/whatsapp/image.jpg"
        )
        assert request.headers["apikey"] == "test-server-secret"
        assert request.headers["Authorization"] == "Bearer test-server-secret"
        return httpx.Response(
            200,
            content=b"\x00\x01exact bytes",
            headers={"Content-Type": "image/jpeg"},
            request=request,
        )

    async def run():
        async with httpx.AsyncClient(transport=make_transport(handler)) as client:
            service = SupabaseStorageService(make_settings(), client=client)
            return await service.download("whatsapp/image.jpg")

    result = asyncio.run(run())
    assert result.content == b"\x00\x01exact bytes"
    assert result.size_bytes == len(b"\x00\x01exact bytes")


def test_download_can_stream_to_destination():
    async def handler(request):
        return httpx.Response(200, content=b"streamed download", request=request)

    async def run():
        destination = io.BytesIO()
        async with httpx.AsyncClient(transport=make_transport(handler)) as client:
            service = SupabaseStorageService(make_settings(), client=client)
            result = await service.download(
                "worker/evidence/photo.png",
                destination=destination,
            )
            return result, destination.getvalue()

    result, bytes_written = asyncio.run(run())
    assert result.content is None
    assert result.size_bytes == len(b"streamed download")
    assert bytes_written == b"streamed download"


def test_successful_deletion():
    requests = []

    async def handler(request):
        requests.append(request)
        return httpx.Response(200, json={}, request=request)

    async def run():
        async with httpx.AsyncClient(transport=make_transport(handler)) as client:
            service = SupabaseStorageService(make_settings(), client=client)
            await service.delete("worker/report/file%25.pdf")

    asyncio.run(run())
    request = requests[0]
    assert request.method == "DELETE"
    assert str(request.url) == (
        "https://project-ref.supabase.co/storage/v1/object/"
        "app-media/worker/report/file%2525.pdf"
    )


@pytest.mark.parametrize(
    ("overrides", "missing"),
    [
        ({"supabase_url": None}, "Supabase Storage is not configured"),
        ({"supabase_secret_key": None}, "Supabase Storage is not configured"),
        (
            {"supabase_secret_key": SecretStr("   ")},
            "Supabase Storage is not configured",
        ),
        ({"supabase_storage_bucket": None}, "Supabase Storage is not configured"),
    ],
)
def test_missing_configuration(overrides, missing):
    async def run():
        service = SupabaseStorageService(make_settings(**overrides))
        await service.upload("key.jpg", b"data", content_type="image/jpeg")

    with pytest.raises(SupabaseStorageConfigurationError, match=missing):
        asyncio.run(run())


@pytest.mark.parametrize("method", ["upload", "download", "delete"])
def test_http_error_response_is_sanitized(method):
    async def handler(request):
        return httpx.Response(
            403,
            text="Bearer test-server-secret super-sensitive-response",
            request=request,
        )

    async def run():
        async with httpx.AsyncClient(transport=make_transport(handler)) as client:
            service = SupabaseStorageService(make_settings(), client=client)
            if method == "upload":
                await service.upload("key.jpg", b"data", content_type="image/jpeg")
            elif method == "download":
                await service.download("key.jpg")
            else:
                await service.delete("key.jpg")

    with pytest.raises(SupabaseStorageHTTPError) as error:
        asyncio.run(run())

    message = str(error.value)
    assert "HTTP 403" in message
    assert "test-server-secret" not in message
    assert "super-sensitive-response" not in message


def test_connection_error_is_sanitized():
    async def handler(request):
        raise httpx.ConnectError(
            "sensitive connection details",
            request=request,
        )

    async def run():
        async with httpx.AsyncClient(transport=make_transport(handler)) as client:
            service = SupabaseStorageService(make_settings(), client=client)
            await service.download("key.jpg")

    with pytest.raises(SupabaseStorageConnectionError) as error:
        asyncio.run(run())

    assert str(error.value) == "Could not connect to Supabase Storage"
    assert "sensitive" not in str(error.value)
    assert "test-server-secret" not in str(error.value)


def test_timeout_is_sanitized():
    async def handler(request):
        raise httpx.ReadTimeout(
            "test-server-secret timed out",
            request=request,
        )

    async def run():
        async with httpx.AsyncClient(transport=make_transport(handler)) as client:
            service = SupabaseStorageService(make_settings(), client=client)
            await service.download("key.jpg")

    with pytest.raises(SupabaseStorageConnectionError) as error:
        asyncio.run(run())

    assert str(error.value) == "Supabase Storage request timed out"
    assert "test-server-secret" not in str(error.value)


@pytest.mark.parametrize(
    "key",
    [
        "",
        "/leading.jpg",
        "trailing/",
        "../outside.jpg",
        "folder/../outside.jpg",
        "folder\\outside.jpg",
    ],
)
def test_invalid_object_key_is_rejected(key):
    async def run():
        service = SupabaseStorageService(make_settings())
        await service.download(key)

    with pytest.raises(
        SupabaseStorageError,
        match="Supabase Storage object key is invalid",
    ):
        asyncio.run(run())


def test_valid_unicode_object_key_is_accepted_and_encoded():
    async def handler(request):
        assert str(request.url) == (
            "https://project-ref.supabase.co/storage/v1/object/authenticated/"
            "app-media/worker/%E8%AF%81%E6%98%8E/photo%20one.jpg"
        )
        return httpx.Response(200, content=b"downloaded", request=request)

    async def run():
        async with httpx.AsyncClient(transport=make_transport(handler)) as client:
            service = SupabaseStorageService(make_settings(), client=client)
            return await service.download("worker/证明/photo one.jpg")

    result = asyncio.run(run())
    assert result.content == b"downloaded"
