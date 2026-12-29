"""只读 LiteLLM 随包词表，校验后交给 tiktoken 的进程缓存（D391）。"""

import hashlib
import os
from collections.abc import Iterator
from contextlib import contextmanager
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory

_ENCODING_HASHES = {
    "cl100k_base": "223921b76ee99bde995b7ff738513eef100fb51d18c93597a113bcffe865b2a7",
    "p50k_base": "94b5ca7dff4d00767bc256fdd1b27e5b17361d7b8a5f968547f9f23eb70d2069",
    "o200k_base": "446a9538cb6c348e3516120d7c08b09f57c36495e2acfffe59a5bf8b0cfb1a2d",
}


def _bundled_directory() -> Path:
    spec = find_spec("litellm")
    if spec is None or spec.origin is None:
        raise ModuleNotFoundError("无法定位 LiteLLM 随包分词表")
    return Path(spec.origin).parent / "litellm_core_utils" / "tokenizers"


def _prepare_cache(source: Path, destination: Path) -> None:
    for name, expected in _ENCODING_HASHES.items():
        url = f"https://openaipublic.blob.core.windows.net/encodings/{name}.tiktoken"
        filename = hashlib.sha1(url.encode(), usedforsecurity=False).hexdigest()
        try:
            data = (source / filename).read_bytes().replace(b"\r\n", b"\n")
        except FileNotFoundError as error:
            raise FileNotFoundError(f"LiteLLM 随包分词表缺失：{name}") from error
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError(f"LiteLLM 随包分词表 SHA-256 校验失败：{name}")
        (destination / filename).write_bytes(data)


@contextmanager
def offline_encoding() -> Iterator[None]:
    """在调用方的导入锁内预热三份词表，覆盖 LiteLLM 导入期间的缓存设置。"""
    import tiktoken

    with TemporaryDirectory(prefix="aureus-tiktoken-") as directory:
        _prepare_cache(_bundled_directory(), Path(directory))
        settings = {
            "TIKTOKEN_CACHE_DIR": directory,
            "CUSTOM_TIKTOKEN_CACHE_DIR": directory,
            "LITELLM_LOCAL_MODEL_COST_MAP": "True",
        }
        previous = {name: os.environ.get(name) for name in settings}
        try:
            os.environ.update(settings)
            for name in _ENCODING_HASHES:
                tiktoken.get_encoding(name)
            yield
        finally:
            for name, value in previous.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value
