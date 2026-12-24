from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from app.ai.code_parser import MAX_BYTES, check_path
from app.models import Application, Generation
from app.services.vue_builder import MAX_DIST, check_asset, validate_dist
from app.services.workspaces import code_directory


def manifest(files: dict[str, str]) -> dict[str, str]:
    return {name: sha256(text.encode()).hexdigest() for name, text in files.items()}


def version_path(root: Path, app: Application, version: Generation) -> Path:
    if version.app_id != app.id or version.user_id != app.user_id or version.id <= 0:
        raise ValueError("版本与应用不匹配")
    workspace = code_directory(root, app)
    versions = workspace / "versions"
    target = versions / str(version.id)
    for directory in (versions, target):
        if directory.is_symlink() or directory.is_junction():
            raise OSError("版本目录不能是链接")
    return target


def write_version(
    root: Path,
    app: Application,
    version: Generation,
    files: dict[str, str],
    dist: dict[str, str] | None = None,
) -> Path:
    target = version_path(root, app, version)
    target.parent.mkdir(mode=0o700, exist_ok=True)
    if target.exists():
        raise FileExistsError("版本已存在")
    if dist is not None:
        validate_dist(dist)
    # Stage on the same volume. A reader never sees an unfinished file set.
    with TemporaryDirectory(dir=target.parent, prefix=".pending-") as tmp:
        for name, text in files.items():
            check_path(name)
            path = Path(tmp) / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as stream:
                stream.write(text.encode())
        if dist is not None:
            for name, text in dist.items():
                path = Path(tmp) / "dist" / name
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("xb") as stream:
                    stream.write(text.encode())
        Path(tmp).rename(target)
    return target


def read_version(
    root: Path, app: Application, version: Generation, *, dist: bool = False
) -> dict[str, str]:
    base = version_path(root, app, version)
    files: dict[str, str] = {}
    remaining = MAX_DIST if dist else MAX_BYTES
    if dist:
        base = base / "dist"
        if base.is_symlink() or base.is_junction() or not version.dist_manifest:
            raise OSError("构建目录不可用")
    expected = version.dist_manifest if dist else version.manifest
    for name, digest in expected.items():
        (check_asset if dist else check_path)(name)
        path = base
        for part in name.split("/"):
            path = path / part
            if path.is_symlink() or path.is_junction():
                raise OSError("代码路径不能是链接")
        if not path.is_file() or not path.resolve().is_relative_to(base.resolve()):
            raise OSError("文件不存在或路径越界")
        with path.open("rb") as stream:
            content = stream.read(remaining + 1)
        remaining -= len(content)
        if remaining < 0 or sha256(content).hexdigest() != digest:
            raise OSError("文件内容不完整")
        try:
            files[name] = content.decode()
        except UnicodeDecodeError:
            raise OSError("文件不是有效的 UTF-8 文本") from None
    if dist:
        validate_dist(files)
    return files
