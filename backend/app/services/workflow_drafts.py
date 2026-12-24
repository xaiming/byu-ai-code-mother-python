"""Immutable UTF-8 snapshots, referenced by hash rather than copying source to Redis."""

import json
import re
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile

from app.ai.code_parser import MAX_BYTES, validate_files
from app.models import Application
from app.services.vue_builder import MAX_DIST, validate_dist
from app.services.workspaces import code_directory


def directory(root: Path, app: Application, run_id: str):
    if not re.fullmatch("[a-f0-9]{32}", run_id):
        raise ValueError("任务编号错误")
    base = code_directory(root, app)
    for part in ("workflows", run_id):
        base = base / part
        if base.is_symlink() or base.is_junction():
            raise OSError("不允许使用链接")
        base.mkdir(exist_ok=True)
    return base


def store(
    root: Path,
    app: Application,
    run_id: str,
    files: dict[str, str],
    *,
    dist: bool = False,
) -> str:
    if dist:
        validate_dist(files)
    elif files:
        validate_files(files)
    base = directory(root, app, run_id)
    data = json.dumps(files, ensure_ascii=False, sort_keys=True).encode()
    ref = sha256(data).hexdigest()
    target = base / (ref + ".json")
    if not target.exists():
        with NamedTemporaryFile(dir=base, delete=False) as f:
            f.write(data)
        Path(f.name).replace(target)
    return ref


def load(
    root: Path, app: Application, run_id: str, ref: str, *, dist: bool = False
) -> dict[str, str]:
    if not re.fullmatch("[a-f0-9]{64}", ref):
        raise ValueError("草稿编号错误")
    target = directory(root, app, run_id) / (ref + ".json")
    if (
        target.is_symlink()
        or not target.is_file()
        or target.stat().st_size > 7 * (MAX_DIST if dist else MAX_BYTES)
    ):
        raise OSError("草稿不可用")
    data = target.read_bytes()
    if sha256(data).hexdigest() != ref:
        raise ValueError("草稿摘要不匹配")
    files = json.loads(data)
    if dist:
        validate_dist(files)
    elif files:
        validate_files(files)
    return files
