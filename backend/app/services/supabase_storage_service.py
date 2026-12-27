import re
from dataclasses import dataclass
from functools import lru_cache
from typing import BinaryIO
from urllib.parse import quote

import httpx
from pydantic import SecretStr

from app.core.config import Settings, get_settings

HTTP_TIMEOUT = httpx.Timeout(
    30.0,
    connect=10.0,
    read=60.0,
    write=60.0,
    pool=10.0,
)


class SupabaseStorageError(RuntimeError):
    """Sanitized error raised by the Supabase Storage service."""


class SupabaseStorageConfigurationError(SupabaseStorageError):
    """Raised when Supabase Storage is not configured."""


class SupabaseStorageHTTPError(SupabaseStorageError):
    """Raised for non-success Supabase Storage HTTP responses."""

    def __init__(self, status_code: int) -> None:
        self.status_code = status_code
        super().__init__(
            f"Supabase Storage request failed with HTTP {status_code}"
        )


class SupabaseStorageConnectionError(SupabaseStorageError):
    """Raised for connection and timeout failures."""


@dataclass(frozen=True)
class SupabaseUploadResult:
    storage_key: str
    bucket: str


@dataclass(frozen=True)
class SupabaseDownloadResult:
    content: bytes | None
    size_bytes: int


UploadContent = bytes | BinaryIO


class _FileAsyncByteStream(httpx.AsyncByteStream):
    def __init__(self, file_object: BinaryIO) -> None:
        self._file_object = file_object

    async def __aiter__(self):
        while True:
            chunk = self._file_object.read(64 * 1024)
            if not chunk:
                break
            yield chunk


def _validate_object_key(storage_key: str) -> str:
    if not isinstance(storage_key, str):
        raise SupabaseStorageError("Supabase Storage object key is invalid")

    key = storage_key.strip()
    if (
        not key
        or key.startswith("/")
        or key.endswith("/")
        or "\\" in key
        or any(ord(character) < 32 for character in key)
        or any(segment in {"", ".", ".."} for segment in key.split("/"))
        or len(key.encode("utf-8")) > 1024
    ):
        raise SupabaseStorageError("Supabase Storage object key is invalid")
    return key


def _validate_content_type(content_type: str) -> str:
    if not isinstance(content_type, str):
        raise SupabaseStorageError("Supabase Storage content type is invalid")

    normalized = content_type.strip()
    if (
        not normalized
        or len(normalized) > 255
        or "\r" in normalized
        or "\n" in normalized
        or re.fullmatch(r"[\x20-\x7e]+", normalized) is None
    ):
        raise SupabaseStorageError("Supabase Storage content type is invalid")
    return normalized


class SupabaseStorageService:
    def __init__(
        self,
        settings: Settings | None = None,
        *,
        client: httpx.AsyncClient | None = None,
        timeout: httpx.Timeout | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._client = client
        self._timeout = timeout or HTTP_TIMEOUT

    def _configuration(self) -> tuple[str, str, str]:
        url = getattr(self._settings, "supabase_url", None)
        secret = getattr(self._settings, "supabase_secret_key", None)
        bucket = getattr(self._settings, "supabase_storage_bucket", None)

        if url is None or secret is None or not bucket:
            raise SupabaseStorageConfigurationError(
                "Supabase Storage is not configured"
            )

        secret_value = (
            secret.get_secret_value()
            if isinstance(secret, SecretStr)
            else str(secret)
        )
        if not secret_value.strip():
            raise SupabaseStorageConfigurationError(
                "Supabase Storage is not configured"
            )

        project_url = str(url).rstrip("/")
        if not project_url:
            raise SupabaseStorageConfigurationError(
                "Supabase Storage is not configured"
            )
        return project_url, secret_value, bucket

    def _headers(self, secret: str, content_type: str | None = None) -> dict[str, str]:
        headers = {
            "apikey": secret,
            "Authorization": f"Bearer {secret}",
        }
        if content_type is not None:
            headers["Content-Type"] = content_type
        return headers

    def _object_url(self, project_url: str, bucket: str, storage_key: str) -> str:
        encoded_bucket = quote(bucket, safe="")
        encoded_key = quote(storage_key, safe="/")
        return (
            f"{project_url}/storage/v1/object/"
            f"{encoded_bucket}/{encoded_key}"
        )

    def _authenticated_object_url(
        self,
        project_url: str,
        bucket: str,
        storage_key: str,
    ) -> str:
        encoded_bucket = quote(bucket, safe="")
        encoded_key = quote(storage_key, safe="/")
        return (
            f"{project_url}/storage/v1/object/authenticated/"
            f"{encoded_bucket}/{encoded_key}"
        )

    async def upload(
        self,
        storage_key: str,
        content: UploadContent,
        *,
        content_type: str,
    ) -> SupabaseUploadResult:
        key = _validate_object_key(storage_key)
        normalized_content_type = _validate_content_type(content_type)
        project_url, secret, bucket = self._configuration()
        request_content: UploadContent | httpx.AsyncByteStream
        if isinstance(content, bytes):
            request_content = content
        else:
            request_content = _FileAsyncByteStream(content)

        url = self._object_url(project_url, bucket, key)
        headers = self._headers(secret, normalized_content_type)
        headers["x-upsert"] = "false"

        try:
            if self._client is not None:
                response = await self._client.post(
                    url,
                    headers=headers,
                    content=request_content,
                )
            else:
                async with httpx.AsyncClient(timeout=self._timeout) as client:
                    response = await client.post(
                        url,
                        headers=headers,
                        content=request_content,
                    )
        except httpx.TimeoutException:
            raise SupabaseStorageConnectionError(
                "Supabase Storage request timed out"
            ) from None
        except httpx.RequestError:
            raise SupabaseStorageConnectionError(
                "Could not connect to Supabase Storage"
            ) from None

        if not 200 <= response.status_code < 300:
            raise SupabaseStorageHTTPError(response.status_code)

        return SupabaseUploadResult(storage_key=key, bucket=bucket)

    async def download(
        self,
        storage_key: str,
        *,
        destination: BinaryIO | None = None,
    ) -> SupabaseDownloadResult:
        key = _validate_object_key(storage_key)
        project_url, secret, bucket = self._configuration()
        url = self._authenticated_object_url(project_url, bucket, key)
        headers = self._headers(secret)

        async def consume(response: httpx.Response) -> SupabaseDownloadResult:
            if not 200 <= response.status_code < 300:
                raise SupabaseStorageHTTPError(response.status_code)

            size_bytes = 0
            if destination is None:
                chunks = []
                async for chunk in response.aiter_bytes():
                    chunks.append(chunk)
                    size_bytes += len(chunk)
                return SupabaseDownloadResult(
                    content=b"".join(chunks),
                    size_bytes=size_bytes,
                )

            async for chunk in response.aiter_bytes():
                destination.write(chunk)
                size_bytes += len(chunk)
            return SupabaseDownloadResult(content=None, size_bytes=size_bytes)

        try:
            if self._client is not None:
                async with self._client.stream(
                    "GET",
                    url,
                    headers=headers,
                ) as response:
                    return await consume(response)
            async with httpx.AsyncClient(timeout=self._timeout) as client, client.stream(
                "GET",
                url,
                headers=headers,
            ) as response:
                return await consume(response)
        except SupabaseStorageHTTPError:
            raise
        except httpx.TimeoutException:
            raise SupabaseStorageConnectionError(
                "Supabase Storage request timed out"
            ) from None
        except httpx.RequestError:
            raise SupabaseStorageConnectionError(
                "Could not connect to Supabase Storage"
            ) from None

    async def delete(self, storage_key: str) -> None:
        key = _validate_object_key(storage_key)
        project_url, secret, bucket = self._configuration()
        url = self._object_url(project_url, bucket, key)
        headers = self._headers(secret)

        try:
            if self._client is not None:
                response = await self._client.delete(url, headers=headers)
            else:
                async with httpx.AsyncClient(timeout=self._timeout) as client:
                    response = await client.delete(url, headers=headers)
        except httpx.TimeoutException:
            raise SupabaseStorageConnectionError(
                "Supabase Storage request timed out"
            ) from None
        except httpx.RequestError:
            raise SupabaseStorageConnectionError(
                "Could not connect to Supabase Storage"
            ) from None

        if not 200 <= response.status_code < 300:
            raise SupabaseStorageHTTPError(response.status_code)


@lru_cache
def get_supabase_storage_service() -> SupabaseStorageService:
    return SupabaseStorageService()
