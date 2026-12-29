"""Decode bounded numeric NPZ members. P13 owns image reuse separately from text."""

import ast
import math
import re
import struct
import zipfile
from io import BytesIO
from typing import Any

from aureus.memory.bundle_format import VECTOR_MEMBERS, MemoryBundle, MemoryBundleError

MAX_VECTOR_BYTES = 16 * 1024 * 1024
_MAX_HEADER = 32 * 1024
_MAX_IDS = 100_000
_MAX_DIMENSION = 8192
_NPY_MAGIC = b"\x93NUMPY"
_DURABLE_FLOAT = "<f"
_NUMBER_TYPES = {
    "f2": "e",
    "f4": "f",
    "f8": "d",
    "i1": "b",
    "i2": "h",
    "i4": "i",
    "i8": "q",
    "u1": "B",
    "u2": "H",
    "u4": "I",
    "u8": "Q",
}


def _header(
    member: Any, info: zipfile.ZipInfo, dimensions: int
) -> tuple[str, tuple[int, ...], int]:
    if member.read(6) != _NPY_MAGIC:
        raise ValueError
    version = member.read(2)
    if version not in (b"\x01\x00", b"\x02\x00", b"\x03\x00"):
        raise ValueError
    size_bytes = 2 if version[0] == 1 else 4
    size = int.from_bytes(member.read(size_bytes), "little")
    if not 0 < size <= _MAX_HEADER:
        raise ValueError
    header = ast.literal_eval(member.read(size).decode("utf8" if version[0] == 3 else "latin1"))
    if not isinstance(header, dict) or header.keys() != {"descr", "fortran_order", "shape"}:
        raise ValueError
    dtype, fortran, shape = header["descr"], header["fortran_order"], header["shape"]
    if (
        not isinstance(dtype, str)
        or fortran is not False
        or not isinstance(shape, tuple)
        or len(shape) != dimensions
    ):
        raise ValueError
    if (
        any(type(value) is not int or value <= 0 for value in shape)
        or shape[0] > _MAX_IDS
        or shape[-1] > (_MAX_IDS if dimensions == 1 else _MAX_DIMENSION)
    ):
        raise ValueError
    return dtype, shape, info.file_size - 8 - size_bytes - size


def _decode_ids(archive: zipfile.ZipFile, info: zipfile.ZipInfo) -> list[str]:
    with archive.open(info) as member:
        dtype, shape, available = _header(member, info, 1)
        match = re.fullmatch(r"([<>])U([1-9][0-9]{0,2})", dtype)
        if match is None:
            raise ValueError
        order, width = match.groups()
        size = int(width) * 4
        if shape[0] * size != available:
            raise ValueError
        encoding = "utf-32-le" if order == "<" else "utf-32-be"
        identifiers = [member.read(size).decode(encoding).rstrip("\0") for _ in range(shape[0])]
        if (
            any(not key or "\0" in key for key in identifiers)
            or len(set(identifiers)) != len(identifiers)
            or member.read(1)
        ):
            raise ValueError
        return identifiers


def _decode_vectors(
    archive: zipfile.ZipFile, info: zipfile.ZipInfo, count: int
) -> tuple[int, list[bytes]]:
    with archive.open(info) as member:
        dtype, shape, available = _header(member, info, 2)
        if dtype[:1] not in ("<", ">", "|") or dtype[1:] not in _NUMBER_TYPES or shape[0] != count:
            raise ValueError
        column_count = shape[1]
        reader = struct.Struct(
            (">" if dtype.startswith(">") else "<") + _NUMBER_TYPES[dtype[1:]] * column_count
        )
        writer = struct.Struct(_DURABLE_FLOAT[0] + _DURABLE_FLOAT[1] * column_count)
        if available != count * reader.size or count * writer.size > MAX_VECTOR_BYTES:
            raise ValueError
        vectors = []
        for _ in range(count):
            values = reader.unpack(member.read(reader.size))
            if not all(math.isfinite(value) for value in values):
                raise ValueError
            vectors.append(writer.pack(*values))
        if member.read(1):
            raise ValueError
        return column_count, vectors


def parse_vectors(payload: bytes) -> tuple[int, dict[str, bytes]]:
    """解析固定版数值归档；不启用 pickle，不接受越界尺寸或附带文件。"""
    try:
        with zipfile.ZipFile(BytesIO(payload)) as archive:
            infos = archive.infolist()
            items = {item.filename: item for item in infos}
            if (
                len(infos) != 2
                or items.keys() != {"ids.npy", "vectors.npy"}
                or sum(item.file_size for item in infos) > MAX_VECTOR_BYTES
            ):
                raise ValueError
            keys = _decode_ids(archive, items["ids.npy"])
            width, vectors = _decode_vectors(archive, items["vectors.npy"], len(keys))
            return width, dict(zip(keys, vectors, strict=True))
    except (
        ValueError,
        TypeError,
        SyntaxError,
        RuntimeError,
        OverflowError,
        NotImplementedError,
        RecursionError,
        OSError,
        EOFError,
        struct.error,
        zipfile.BadZipFile,
    ) as error:
        raise MemoryBundleError("向量成员必须是大小受限的有限数值 NPZ。") from error


VECTOR_REBUILD_REASON = "由本机嵌入模型重建"


def prepare_vectors(bundle: MemoryBundle) -> list[dict[str, Any]]:
    """Reject invalid text and graph vectors and report valid ones as skipped (D105)."""
    report: list[dict[str, Any]] = []
    for member in sorted(bundle.binary_members.keys() & VECTOR_MEMBERS):
        if member == "vectors/images.npz":
            # P13 validates this member against the installed P8 route and its asset.
            continue
        parse_vectors(bundle.binary_members[member])
        report.append({"name": member, "status": "skip", "reason": VECTOR_REBUILD_REASON})
    return report
