"""在临时 Git 仓库里验证配套源码只来自指定提交。"""

import hashlib
import io
import stat
import subprocess
from pathlib import Path
from zipfile import ZipFile

import pytest

from scripts import check_wheel, release_source

SOURCE = "aureus/example.py"
CONSOLE = "frontend/aureus-console"
INCLUDED = {
    SOURCE,
    "LICENSE",
    "docs/README.md",
    "docs/handbook/frontend.md",
    "docs/handbook/plugin-ui.md",
    "docs/task-template.md",
    "docs/windows-distribution.md",
    "tests/memory/sources/memory.md",
    "tests/memory/sources/media.md",
    "tests/memory/sources/images.md",
    "tests/memory/sources/vision.md",
    "aureus/builtin_plugins/meme-wiki/backend.py",
    "aureus/builtin_plugins/meme-wiki/entry.json",
    "aureus/builtin_plugins/meme-wiki/manifest.json",
    "aureus/builtin_plugins/meme-wiki/README.md",
    "aureus/builtin_plugins/welcome-panel/backend.py",
    "aureus/builtin_plugins/welcome-panel/entry.json",
    "aureus/builtin_plugins/welcome-panel/manifest.json",
    "aureus/builtin_plugins/welcome-panel/README.md",
    f"{CONSOLE}/examples/reading-list/manifest.json",
    f"{CONSOLE}/examples/reading-list/entry.json",
    f"{CONSOLE}/tests/plugin-descriptions.json",
    f"{CONSOLE}/tests/plugin-host/index.html",
    "THIRD_PARTY.md",
    "uv.lock",
    "pyproject.toml",
    "config/identity.example.toml",
    "scripts/build_console.py",
    "scripts/build-launcher.ps1",
    "scripts/WindowsLauncher.manifest",
    "scripts/DesktopRuntime.cs",
    "scripts/DesktopWindow.cs",
    "scripts/webview2/LICENSE.txt",
    "scripts/webview2/NOTICE.txt",
    "scripts/webview2/Microsoft.Web.WebView2.Core.dll",
    "scripts/webview2/Microsoft.Web.WebView2.WinForms.dll",
    "scripts/webview2/WebView2Loader.dll",
    "scripts/console_notices.py",
    "assets/logo/logo.svg",
    "aureus/web/static/console-NOTICES.txt",
    "aureus/web/static/console/assets/test.js.gz",
    "migrations/versions/0001.py",
    f"{CONSOLE}/package-lock.json",
    "预览界面.cmd",
    "预览实页.cmd",
    "scripts/launch_live_console.py",
    f"{CONSOLE}/live.config.ts",
    f"{CONSOLE}/preview/index.html",
    f"{CONSOLE}/preview/main.tsx",
    f"{CONSOLE}/preview/tune.css",
    f"{CONSOLE}/preview/vite.config.ts",
    f"{CONSOLE}/scripts/check-ui-guardrails.test.ts",
    f"{CONSOLE}/scripts/composition-css.mjs",
    f"{CONSOLE}/scripts/composition-dashboard.mjs",
    f"{CONSOLE}/scripts/composition-editing.mjs",
    f"{CONSOLE}/scripts/composition-entry.mjs",
    f"{CONSOLE}/scripts/composition-graph.mjs",
    f"{CONSOLE}/scripts/composition-graph-routes.mjs",
    f"{CONSOLE}/scripts/composition-graph.test.ts",
    f"{CONSOLE}/scripts/composition-inbox.mjs",
    f"{CONSOLE}/scripts/composition-learning.mjs",
    f"{CONSOLE}/scripts/composition-management.mjs",
    f"{CONSOLE}/scripts/composition-media.mjs",
    f"{CONSOLE}/scripts/composition-memory.mjs",
    f"{CONSOLE}/scripts/composition-owners.mjs",
    f"{CONSOLE}/scripts/composition-resources.mjs",
    f"{CONSOLE}/scripts/composition-rules.mjs",
    f"{CONSOLE}/scripts/composition-rules.test.ts",
    f"{CONSOLE}/scripts/composition-streams.mjs",
    f"{CONSOLE}/src/lib/generated/api-types.ts",
    f"{CONSOLE}/src/lib/generated/openapi.json",
    f"{CONSOLE}/src/route.test.tsx",
    f"{CONSOLE}/tests/plugin-host/fixture.tsx",
}
EXCLUDED = {
    "Aureus.exe",
    "scripts/webview2/other.dll",
    "docs/notes.md",
    "docs/handbook/private.md",
    "docs/tasks/internal.md",
    "docs/archive/notes.md",
    "docs/decisions-archive-d1-d200.md",
    "docs/handoff.md",
    "tests/memory/sources/local.md",
    "CODEX_PROGRESS.md",
    "aureus/builtin_plugins/meme-wiki/entry.js",
    "aureus/builtin_plugins/welcome-panel/entry.js",
    "aureus/builtin_plugins/extra/entry.json",
    f"{CONSOLE}/tests/private.json",
    f"{CONSOLE}/preview/private.css",
    f"{CONSOLE}/examples/reading-list/private.json",
    f"{CONSOLE}/scripts/composition-inventory.json",
    "config/private.toml",
    "aureus_home/test.py",
    "aureus/web/static/config.json",
    "aureus/web/static/memory-graph.js",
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


def test_public_checkout_excludes_private_files_without_local_git_rules(tmp_path: Path) -> None:
    git(tmp_path, "init", "-q")
    rules = Path(__file__).resolve().parents[1] / ".gitignore"
    (tmp_path / ".gitignore").write_bytes(rules.read_bytes())
    private = {
        "CODEX_PROGRESS.md",
        ".claude/settings.json",
        ".env",
        ".env.local",
        "config/identity.toml",
        "config/models.toml",
        "config/aureus.toml",
        "config/private.toml",
        "aureus-home.txt",
        "aureus_home/config/web_password.argon2",
        "alternate/secrets.key",
        "alternate/secrets.vault",
        "alternate/data/aureus.db-wal",
        "SnowLuma/config/onebot_10000.json",
        "docs/decisions-archive-d1-d200.md",
        "docs/archive/notes.md",
        "docs/handoff.md",
        "docs/tasks/internal.md",
    }
    public = {
        ".env.example",
        "Aureus.exe",
        "uv.lock",
        "config/identity.example.toml",
        "config/models.example.toml",
        "config/aureus.example.toml",
        "frontend/aureus-console/src/routes/config/index.tsx",
        *release_source.PUBLIC_DOCUMENTS,
    }
    ignored = git(
        tmp_path,
        "-c",
        "core.excludesFile=",
        "check-ignore",
        "--stdin",
        data="\n".join(sorted(private | public)).encode(),
    )
    assert set(ignored.splitlines()) == private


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
    assert not release_source.REQUIRED & EXCLUDED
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


@pytest.fixture
def release_repository(repository: Path) -> Path:
    omitted = [name for name in EXCLUDED if name.startswith("aureus/")]
    git(repository, "update-index", "--force-remove", *omitted)
    (repository / "pyproject.toml").write_bytes(b'[project]\nname="aureus"\nversion="1.0"\n')
    git(repository, "add", "pyproject.toml")
    commit(repository)
    return repository


def fake_build(root: Path, output: Path, change: str = "") -> Path:
    assert not (root / ".git").exists()
    assert not (root / "aureus/untracked.py").exists()
    assert (root / SOURCE).read_bytes() == f"{SOURCE}\n".encode()
    assert (root / "README.md").read_bytes() == b"README.md\n"
    assert (root / f"{CONSOLE}/package-lock.json").is_file()
    if change == "failure":
        raise subprocess.CalledProcessError(1, ["uv", "build"])
    wheel = output / "aureus-1.0-py3-none-any.whl"
    with ZipFile(wheel, "x") as archive:
        for path in root.rglob("*"):
            name = path.relative_to(root).as_posix()
            if not path.is_file():
                continue
            if name in {"LICENSE", "THIRD_PARTY.md"}:
                name = f"aureus-1.0.dist-info/licenses/{name}"
            elif name != "alembic.ini" and not name.startswith(("aureus/", "migrations/")):
                continue
            if name == release_source.SOURCE_ZIP:
                if change == "missing":
                    continue
                if change == "modified":
                    path.write_bytes(b"not the verified ZIP")
            if name == SOURCE and change == "source":
                path.write_bytes(b"modified")
            archive.writestr(name, path.read_bytes())
    return wheel


def test_release_wheel_embeds_the_verified_snapshot(
    release_repository: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = release_repository
    commit_id = git(root, "rev-parse", "HEAD")
    (root / SOURCE).write_bytes(b"dirty\r\n")
    (root / "README.md").write_bytes(b"README.md\r\n")
    (root / "aureus/untracked.py").write_bytes(b"untracked")
    git(root, "add", SOURCE)
    monkeypatch.setattr(check_wheel, "build_wheel", fake_build)
    assert release_source.main(["--check-wheel"]) == 0
    assert not list(root.rglob("*.whl"))
    assert not (root / release_source.SOURCE_ZIP).exists()
    capsys.readouterr()
    destination = root / "release"
    assert release_source.main(["--wheel", str(destination)]) == 0
    report = capsys.readouterr().out
    [wheel] = destination.iterdir()
    assert hashlib.sha256(wheel.read_bytes()).hexdigest() in report
    with ZipFile(wheel) as package:
        source = package.read("aureus/web/static/aureus-source.zip")
        assert hashlib.sha256(source).hexdigest() in report
        with ZipFile(io.BytesIO(source)) as archive:
            assert archive.comment == f"git-commit: {commit_id}".encode()
            assert release_source.SOURCE_ZIP not in archive.namelist()
            assert archive.read(SOURCE) == package.read(SOURCE) == f"{SOURCE}\n".encode()
    assert not (root / release_source.SOURCE_ZIP).exists()


@pytest.mark.parametrize("change", ["missing", "modified", "source", "failure"])
def test_failed_release_leaves_no_output(
    release_repository: Path, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    destination = release_repository / "release"
    monkeypatch.setattr(check_wheel, "build_wheel", lambda root, out: fake_build(root, out, change))
    assert release_source.main(["--wheel", str(destination)]) == 1
    assert not destination.exists()


def test_release_rejects_existing_directory_or_omitted_runtime_files(
    release_repository: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(check_wheel, "build_wheel", lambda *_: pytest.fail("不得进入构建"))
    assert release_source.main(["--wheel", str(release_repository)]) == 1
    assert "已存在" in capsys.readouterr().err
    for name in ("aureus/extra.dat", "migrations/extra.dat"):
        (release_repository / name).write_bytes(b"extra")
        git(release_repository, "add", "--force", name)
        commit(release_repository)
        assert release_source.main(["--check-wheel"]) == 1
        assert name in capsys.readouterr().err
        git(release_repository, "update-index", "--force-remove", name)
