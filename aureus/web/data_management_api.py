"""Authenticated portable exports and confirmed, offline restoration (D578)."""

import asyncio
import logging
import os
import re
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import asynccontextmanager, contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Lock
from typing import Annotated, Literal
from uuid import uuid4

from anyio import open_file
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from aureus.common import AureusPaths, Clock
from aureus.core.data_management import (
    Group,
    PendingImportError,
    has_pending_import,
    inspect_package,
    queue_import,
)
from aureus.core.database_operation import DatabaseOperationBusyError
from aureus.core.portability import MAX_TOTAL_BYTES, PortabilityError, export_data

from .auth import MAX_PASSWORD_LENGTH, WebAuth
from .config_api import _body, _confirm, _request_contract, _translate_errors
from .config_files import ConfigService

logger = logging.getLogger(__name__)
_PREFIX = "/api/data-management"
_EXPORTS = _PREFIX + "/exports"
_ZIP = "application/zip"
_BINARY = {_ZIP: {"schema": {"type": "string", "format": "binary"}}}
_RETENTION = timedelta(hours=24)
_PURGE_INTERVAL = timedelta(minutes=15)
# Allow the manifest, ZIP headers and compression overhead above the uncompressed limit.
_MAX_UPLOAD_BYTES = MAX_TOTAL_BYTES + 64 * 1024**2
_ID = r"^[0-9a-f]{32}$"
_STAMP = "%Y%m%d-%H%M%S-%f"
_EXPORTED = re.compile(r"Aureus-([0-9]{8}-[0-9]{6}-[0-9]{6})-([0-9a-f]{32})\.zip")
_UPLOADED = re.compile(r"[0-9a-f]{32}\.zip")
_PARTIAL = re.compile(r"[0-9a-f]{32}\.tmp")


class ExportOptions(BaseModel):
    """Only these groups are optional on export."""

    model_config = ConfigDict(extra="forbid", strict=True)
    plugins: bool
    logs: bool


class ExportItem(BaseModel):
    """Public metadata for one unexpired archive."""

    id: str
    filename: str
    size: int
    created_at: datetime
    expires_at: datetime


class ExportHistory(BaseModel):
    """The page can recover pending status on reload."""

    items: list[ExportItem]
    pending: bool


class PackageInspection(BaseModel):
    """The file handle identifies one verified upload, independent of the local name."""

    id: str
    groups: list[Group]


class ImportSelection(BaseModel):
    """Explicitly confirm a nonempty selection from a trusted upload."""

    model_config = ConfigDict(extra="forbid", strict=True)
    id: str = Field(pattern=_ID)
    groups: list[Group] = Field(min_length=1, max_length=4)
    confirm: Literal[True]
    password: str = Field(min_length=1, max_length=MAX_PASSWORD_LENGTH)


class PendingImport(BaseModel):
    """Acceptance for the next startup does not mean placement succeeded."""

    pending: Literal[True]


def _renew(path: Path, now: datetime) -> None:
    timestamp = now.timestamp()
    os.utime(path, (timestamp, timestamp))


def _archive_name(created: datetime, identifier: str) -> str:
    return f"Aureus-{created.strftime(_STAMP)}-{identifier}.zip"


def _download_name(created: datetime, identifier: str) -> str:
    return f"Aureus-{created:%Y%m%d-%H%M%S}-{identifier[:6]}.zip"


class TransferFiles:
    """Keep creation in the filename and last download in mtime across restarts."""

    def __init__(self, paths: AureusPaths, clock: Clock) -> None:
        self.paths = paths
        self.clock = clock
        self._lock = Lock()

    def _folder(self, name: str) -> Path:
        directory = self.paths.transfers_dir / name
        if not directory.resolve().is_relative_to(self.paths.home.resolve()):
            raise OSError("Transfer directory outside data root")
        for folder in (self.paths.transfers_dir, directory):
            if folder.is_symlink() or folder.is_junction():
                raise OSError("Linked transfer directory")
            folder.mkdir(exist_ok=True)
        return directory

    def _active(self, folder: Path, pattern: re.Pattern[str]) -> Iterator[tuple[Path, datetime]]:
        now = self.clock.now()
        for path in folder.iterdir():
            if not (pattern.fullmatch(path.name) or _PARTIAL.fullmatch(path.name)):
                continue
            if path.is_symlink() or not path.is_file():
                continue
            expires = datetime.fromtimestamp(path.stat().st_mtime, UTC) + _RETENTION
            if expires <= now:
                path.unlink()
            elif path.suffix == ".zip":
                yield path, expires

    def _history(self) -> list[ExportItem]:
        items: list[ExportItem] = []
        for path, expires in self._active(self._folder("exports"), _EXPORTED):
            stamp, identifier = path.stem.removeprefix("Aureus-").rsplit("-", 1)
            try:
                created_at = datetime.strptime(stamp, _STAMP).replace(tzinfo=UTC)
            except ValueError:
                # An unrelated ZIP with an invalid timestamp is not a generated export.
                continue
            items.append(
                ExportItem(
                    id=identifier,
                    filename=_download_name(created_at, identifier),
                    size=path.stat().st_size,
                    created_at=created_at,
                    expires_at=expires,
                )
            )
        return sorted(items, key=lambda item: item.created_at, reverse=True)

    def history(self) -> ExportHistory:
        """Expire both types of package even if a user only visits the history."""
        with self._lock:
            list(self._active(self._folder("uploads"), _UPLOADED))
            return ExportHistory(items=self._history(), pending=has_pending_import(self.paths))

    async def _purge(self) -> None:
        while True:
            try:
                await asyncio.to_thread(self.history)
            except OSError as error:
                logger.error("数据包过期清理失败 error_type=%s", type(error).__name__)
            await asyncio.sleep(_PURGE_INTERVAL.total_seconds())

    @asynccontextmanager
    async def lifespan(self, _app: FastAPI) -> AsyncIterator[None]:
        """Reclaim expired archives even if nobody reopens the page."""
        async with asyncio.TaskGroup() as tasks:
            task = tasks.create_task(self._purge(), name="aureus-transfer-expiry")
            try:
                yield
            finally:
                task.cancel()

    def export(self, options: ExportOptions) -> ExportItem:
        """Use the CLI snapshot path but opt in to plugins and logs independently."""
        folder = self._folder("exports")
        identifier = uuid4().hex
        partial = folder / f"{identifier}.tmp"
        export_data(
            self.paths,
            partial,
            self.clock,
            include_logs=options.logs,
            include_plugins="list" if options.plugins else False,
        )
        try:
            with self._lock:
                created = self.clock.now()
                archive = folder / _archive_name(created, identifier)
                _renew(partial, created)
                partial.rename(archive)
                return ExportItem(
                    id=identifier,
                    filename=_download_name(created, identifier),
                    size=archive.stat().st_size,
                    created_at=created,
                    expires_at=created + _RETENTION,
                )
        finally:
            partial.unlink(missing_ok=True)

    def download(self, identifier: str) -> FileResponse:
        """Only files enumerated in the live history can be downloaded."""
        with self._lock:
            for item in self._history():
                if item.id == identifier:
                    path = self._folder("exports") / _archive_name(item.created_at, item.id)
                    _renew(path, self.clock.now())
                    return FileResponse(
                        path,
                        filename=item.filename,
                        media_type=_ZIP,
                        headers={"Cache-Control": "no-store"},
                    )
        raise HTTPException(404, "导出记录不存在或已过期。")

    async def inspect(self, request: Request) -> PackageInspection:
        """Stream to the data drive and retain only a successfully checked package."""
        folder = await asyncio.to_thread(self._folder, "uploads")
        identifier = uuid4().hex
        path = folder / f"{identifier}.tmp"
        size = 0
        try:
            async with await open_file(path, "xb") as target:
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > _MAX_UPLOAD_BYTES:
                        raise HTTPException(413, "数据包超过上传大小上限。")
                    await target.write(chunk)
            return await asyncio.to_thread(self._verify_upload, path)
        finally:
            await asyncio.to_thread(path.unlink, missing_ok=True)

    def _verify_upload(self, path: Path) -> PackageInspection:
        groups = inspect_package(path)
        with self._lock:
            _renew(path, self.clock.now())
            path.rename(path.with_suffix(".zip"))
        return PackageInspection(id=path.stem, groups=groups)

    def queue(self, selection: ImportSelection) -> None:
        """Resolve the verified file and let Core check the selection again."""
        with self._lock:
            if has_pending_import(self.paths):
                raise HTTPException(409, "已有待导入的数据包，请重启后再试。")
            for archive, _expires in self._active(self._folder("uploads"), _UPLOADED):
                if archive.stem == selection.id:
                    queue_import(self.paths, archive, selection.groups)
                    return
        raise HTTPException(404, "数据包不存在或已过期，请重新选择。")


@contextmanager
def _transfer_errors() -> Iterator[None]:
    # Core diagnostics can contain private filenames or absolute paths.
    try:
        yield
    except PendingImportError as error:
        raise HTTPException(409, "已有待导入的数据包，请重启后再试。") from error
    except PortabilityError as error:
        raise HTTPException(422, "无法校验数据包，请检查文件和所选内容。") from error
    except OSError as error:
        raise HTTPException(500, "读写数据包失败，请检查磁盘空间和目录权限。") from error


def register_data_management_routes(
    app: FastAPI,
    files: TransferFiles,
    config: ConfigService,
    auth: WebAuth,
    require_ready: Callable[..., Awaitable[str]],
    same_origin: Callable[[Request], bool],
    active_session: Callable[[str], bool],
) -> None:
    """Expose only the authenticated, same-origin data management controls."""

    async def access(
        request: Request, response: Response, token: Annotated[str, Depends(require_ready)]
    ) -> str:
        if request.method == "POST" and not same_origin(request):
            raise HTTPException(403, "请在当前网页上操作数据包。")
        response.headers["Cache-Control"] = "no-store"
        return token

    @app.get(_EXPORTS)
    async def list_exports(_token: Annotated[str, Depends(access)]) -> ExportHistory:
        with _transfer_errors():
            return await asyncio.to_thread(files.history)

    @app.post(_EXPORTS)
    async def create_export(
        options: ExportOptions, _token: Annotated[str, Depends(access)]
    ) -> ExportItem:
        try:
            return await asyncio.to_thread(files.export, options)
        except PortabilityError as error:
            if isinstance(error.__cause__, DatabaseOperationBusyError):
                raise HTTPException(409, "数据库正在备份或升级，请稍后重试。") from error
            raise HTTPException(500, "导出失败，请检查数据完整性和磁盘空间。") from error
        except OSError as error:
            raise HTTPException(500, "无法写入导出目录，请检查磁盘空间和目录权限。") from error

    @app.get(_EXPORTS + "/{id}", response_class=FileResponse, responses={200: {"content": _BINARY}})
    async def download_export(id: str, _token: Annotated[str, Depends(access)]) -> FileResponse:
        with _transfer_errors():
            return await asyncio.to_thread(files.download, id)

    @app.post(
        _PREFIX + "/inspect",
        openapi_extra={"requestBody": {"required": True, "content": _BINARY}},
    )
    async def inspect_upload(
        request: Request, _token: Annotated[str, Depends(access)]
    ) -> PackageInspection:
        if request.headers.get("content-type") != _ZIP:
            raise HTTPException(415, "请选择 Aureus 导出的 .zip 数据包。")
        with _transfer_errors():
            return await files.inspect(request)

    @app.post(_PREFIX + "/import", openapi_extra=_request_contract(ImportSelection))
    async def confirm_import(
        request: Request, token: Annotated[str, Depends(access)]
    ) -> PendingImport:
        # Keep passwords out of FastAPI's validation error details.
        raw = await _body(request)
        try:
            selection = ImportSelection.model_validate(raw)
        except ValidationError:
            raise HTTPException(422, "请确认数据包、导入内容和密码。") from None
        if raw["confirm"] is not True or len(set(selection.groups)) != len(selection.groups):
            raise HTTPException(422, "请核对导入内容并确认。")
        with _translate_errors(config):
            await _confirm(auth, raw, request)
        if not await asyncio.to_thread(active_session, token):
            raise HTTPException(401, "请先登录。")
        with _transfer_errors():
            await asyncio.to_thread(files.queue, selection)
        return PendingImport(pending=True)
