from pathlib import Path

from app.models import Application


def code_directory(root: Path, app: Application) -> Path:
    """Use database IDs only. The configured storage root is private to the service."""
    if app.user_id <= 0 or app.id <= 0:
        raise ValueError("应用尚未持久化")
    owner = root / str(app.user_id)
    directory = owner / str(app.id)
    for path in (root, owner, directory):
        if path.is_symlink() or path.is_junction():
            raise OSError("代码目录不能为链接")
    if not directory.resolve().is_relative_to(root.resolve()):
        raise OSError("代码目录越界")
    return directory


def create_directory(root: Path, app: Application) -> Path:
    directory = code_directory(root, app)
    directory.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    directory.mkdir(mode=0o700)
    return directory


def archive_directory(root: Path, app: Application) -> tuple[Path, Path] | None:
    directory = code_directory(root, app)
    if not directory.exists():
        return None
    archived = directory.with_name(f".deleted-{app.id}")
    if (
        not directory.is_dir()
        or archived.exists()
        or archived.is_symlink()
        or archived.is_junction()
    ):
        raise OSError("归档目录冲突")
    directory.rename(archived)
    return directory, archived
