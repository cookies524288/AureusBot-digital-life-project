"""在临时 Git 仓库里验证配套源码只来自指定提交。"""

import hashlib
import stat
import subprocess
from pathlib import Path
from zipfile import ZipFile

import pytest

from scripts import release_source

SOURCE = "aureus/example.py"
CONSOLE = "frontend/aureus-console"
INCLUDED = {
    SOURCE,
    "LICENSE",
    "THIRD_PARTY.md",
    "uv.lock",
    "pyproject.toml",
    "config/identity.example.toml",
    "scripts/build_console.py",
    "scripts/build-launcher.ps1",
    "scripts/console_notices.py",
    "assets/logo/logo.svg",
    "aureus/web/static/console-NOTICES.txt",
    "aureus/web/static/console/assets/test.js.gz",
    "aureus/builtin_plugins/test/entry.js",
    "migrations/versions/0001.py",
    f"{CONSOLE}/package-lock.json",
    f"{CONSOLE}/scripts/check-ui-guardrails.test.ts",
    f"{CONSOLE}/src/lib/generated/api-types.ts",
    f"{CONSOLE}/src/lib/generated/openapi.json",
    f"{CONSOLE}/src/route.test.tsx",
    f"{CONSOLE}/tests/plugin-host/fixture.tsx",
}
EXCLUDED = {
    "Aureus.exe",
    "docs/notes.md",
    "config/private.toml",
    "aureus_home/test.py",
    "aureus/web/static/config.json",
    "aureus/.env.test",
    "aureus/sub/local.toml",
    "scripts/internal.py",
    "frontend/other/src/main.tsx",
    f"{CONSOLE}/src/node_modules/dependency/test.ts",
    f"{CONSOLE}/src/.local/test.ts",
    f"{CONSOLE}/src/private.json",
}


def git(root: Path, *args: str, data: bytes = b"") -> str:
    return subprocess.check_output(["git", *args], cwd=root, input=data).decode("ascii").strip()


def commit(root: Path) -> str:
    git(root, "commit", "-qm", "fixture", "--allow-empty")
    return git(root, "rev-parse", "HEAD")


@pytest.fixture
def repository(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    monkeypatch.setattr(release_source, "PROJECT_ROOT", root)
    git(root, "init", "-q")
    git(root, "config", "user.name", "Fixture")
    git(root, "config", "user.email", "fixture@example.invalid")
    git(root, "config", "commit.gpgSign", "false")
    git(root, "config", "core.autocrlf", "false")
    for name in release_source.REQUIRED | INCLUDED | EXCLUDED:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(f"{name}\n".encode())
    git(root, "add", "--force", ".")
    commit(root)
    return root


def test_snapshot_is_reproducible_and_uses_only_head(
    repository: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = repository / "source.zip"
    commit_id = git(repository, "rev-parse", "HEAD")
    (repository / SOURCE).write_bytes(b"dirty\r\n")
    (repository / "README.md").write_bytes(b"README.md\r\n")
    (repository / "aureus/untracked.py").write_bytes(b"untracked")
    git(repository, "add", SOURCE)
    assert release_source.main(["--output", str(path)]) == 0
    original = path.read_bytes()
    report = capsys.readouterr().out
    assert commit_id in report
    assert hashlib.sha256(original).hexdigest() in report
    with ZipFile(path) as archive:
        assert archive.comment == f"git-commit: {commit_id}".encode()
        assert set(archive.namelist()) == release_source.REQUIRED | INCLUDED
        for name in archive.namelist():
            assert archive.read(name) == f"{name}\n".encode()
    assert release_source.main(["--check", str(path)]) == 0
    assert release_source.main(["--output", str(path)]) == 1
    assert path.read_bytes() == original
    assert release_source.main([]) == 0
    assert hashlib.sha256(original).hexdigest() in capsys.readouterr().out.splitlines()[-1]
    assert list(repository.glob("*.zip")) == [path]


def test_same_tree_new_commit_is_not_the_same_release(repository: Path) -> None:
    path = repository / "source.zip"
    assert release_source.main(["--output", str(path)]) == 0
    commit(repository)
    assert release_source.main(["--check", str(path)]) == 1


@pytest.mark.parametrize("change", ["missing", "empty", "link"])
def test_invalid_commit_cannot_produce_a_release(repository: Path, change: str) -> None:
    name = f"{CONSOLE}/package-lock.json"
    if change == "missing":
        git(repository, "update-index", "--force-remove", name)
    else:
        mode = "120000" if change == "link" else "100644"
        target = b"../../README.md" if change == "link" else b""
        blob = git(repository, "hash-object", "-w", "--stdin", data=target)
        git(repository, "update-index", "--cacheinfo", f"{mode},{blob},{name}")
    commit(repository)
    path = repository / "source.zip"
    assert release_source.main(["--output", str(path)]) == 1
    assert not path.exists()


@pytest.mark.parametrize("change", ["missing", "extra", "duplicate", "content", "link"])
def test_rejects_modified_members_without_writing(repository: Path, change: str) -> None:
    path = repository / "source.zip"
    bad = repository / "modified.zip"
    assert release_source.main(["--output", str(path)]) == 0
    with ZipFile(path) as source, ZipFile(bad, "x") as output:
        output.comment = source.comment
        for member in source.infolist():
            content = source.read(member)
            if member.filename == SOURCE:
                if change == "missing":
                    continue
                if change == "content":
                    content = b"x" * len(content)
                if change == "link":
                    member.external_attr = (stat.S_IFLNK | 0o777) << 16
            output.writestr(member, content)
        if change == "extra":
            output.writestr("../outside.py", b"extra")
        if change == "duplicate":
            with pytest.warns(UserWarning, match="Duplicate name"):
                output.writestr(SOURCE, b"duplicate")
    original = bad.read_bytes()
    assert release_source.main(["--check", str(bad)]) == 1
    assert bad.read_bytes() == original
