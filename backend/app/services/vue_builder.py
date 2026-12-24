"""Build untrusted Vite projects in ephemeral Docker containers.

The host only runs the Docker CLI. Project code, npm scripts and Vite configs
execute inside a read-only, resource-limited container without network access.
"""

import asyncio
import json
import logging
import re
from html.parser import HTMLParser
from pathlib import Path
from time import monotonic
from uuid import uuid4

from fastapi import HTTPException

from app.ai.code_parser import RESERVED, InvalidProject, validate_project
from app.core.config import Settings

IMAGE = "node:22-bookworm-slim"
CACHE = "byu-python-vue-npm-cache"
MAX_DIST = 4 * 1024 * 1024
MAX_DIST_FILES = 128
LOG_LIMIT = 6000
logger = logging.getLogger(__name__)

COMMON = [
    "--pull=never",
    "--read-only",
    "--cap-drop=ALL",
    "--security-opt=no-new-privileges",
    "--memory=1g",
    "--cpus=2",
    "--pids-limit=128",
    "--tmpfs=/tmp:rw,size=128m,mode=1777",
    "--log-driver=none",
    "--env=NO_COLOR=1",
    "--env=NODE_OPTIONS=--max-old-space-size=512",
]
DIST_SUFFIXES = (".js", ".css", ".json", ".svg", ".html")
PACKAGE_NAME = re.compile(r"(?:@[a-z0-9_.-]+/)?[a-z0-9][a-z0-9_.-]{0,99}")
VERSION_SPEC = re.compile(r"(?:[~^]?\d+(?:\.\d+){0,2}(?:-[\w.-]+)?|latest)")
DOCKER_DOWN = (
    "cannot connect to the docker daemon",
    "is the docker daemon running",
    "permission denied while trying to connect",
    "error during connect",
    "docker api",
)


class DistEntry(HTMLParser):
    def __init__(self):
        super().__init__()
        self.scripts: set[str] = set()
        self.styles: set[str] = set()
        self.inline_script = False
        self._in_script = False

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "script":
            source = attributes.get("src")
            if source:
                self.scripts.add(source)
            else:
                self._in_script = True
        if (
            tag == "link"
            and "stylesheet" in (attributes.get("rel") or "").lower().split()
        ):
            href = attributes.get("href")
            if href:
                self.styles.add(href)

    def handle_data(self, data):
        if self._in_script and data.strip():
            self.inline_script = True

    def handle_endtag(self, tag):
        if tag == "script":
            self._in_script = False


def check_asset(name: str) -> None:
    if not isinstance(name, str):
        raise ValueError("dist 文件路径无效")
    parts = name.split("/")
    if (
        len(name) > 180
        or len(parts) > 10
        or not name.endswith(DIST_SUFFIXES)
        or any(
            not re.fullmatch(r"[\w@-][\w@.-]{0,99}", part)
            or part.endswith(".")
            or RESERVED.fullmatch(part.split(".")[0])
            for part in parts
        )
    ):
        raise ValueError("dist 文件路径无效")


def validate_dist(files) -> None:
    if not isinstance(files, dict) or not 1 <= len(files) <= MAX_DIST_FILES:
        raise ValueError("dist 文件数量无效")
    size = 0
    seen: set[str] = set()
    for name, text in files.items():
        check_asset(name)
        if not isinstance(text, str) or name.casefold() in seen:
            raise ValueError("dist 文件无效")
        seen.add(name.casefold())
        size += len(text.encode())
    if size > MAX_DIST:
        raise ValueError("dist 文件过大")
    html = files.get("index.html", "")
    if not isinstance(html, str) or not re.search(r"<html\b", html, re.I):
        raise ValueError("缺少可执行入口")
    entry = DistEntry()
    entry.feed(html)
    entry.close()
    scripts = {s for s in entry.scripts if s and not s.startswith("data:")}
    styles = {s for s in entry.styles if s and not s.startswith("data:")}
    if not entry.scripts and not entry.inline_script:
        raise ValueError("缺少可执行入口")
    for raw in scripts | styles:
        name = raw.split("?")[0].removeprefix("./")
        if not files.get(name, "").strip():
            raise ValueError("入口资源缺失")


def package(files: dict[str, str]) -> dict:
    try:
        validate_project("vue_project", files)
        pkg = json.loads(files["package.json"])
    except InvalidProject as exc:
        raise HTTPException(422, str(exc)) from None
    # Only this registry manifest enters the networked npm process.
    deps = {**pkg["dependencies"], **pkg.get("devDependencies", {})}
    if len(deps) > 30 or not all(
        isinstance(name, str)
        and PACKAGE_NAME.fullmatch(name)
        and isinstance(spec, str)
        and VERSION_SPEC.fullmatch(spec)
        for name, spec in deps.items()
    ):
        raise HTTPException(
            422, "依赖名称或版本格式无效，请使用 npm 包名和明确的版本号"
        )
    if pkg["scripts"].get("build") != "vite build":
        raise HTTPException(422, "package.json 的 build 脚本必须为 vite build")
    return {"private": True, "dependencies": deps}


def clean(raw: bytes) -> str:
    text = raw.decode("utf-8", "replace")
    text = re.sub(r"\x1b\[[\d;]*[a-zA-Z]", "", text)
    text = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "", text)
    text = re.sub(r"https?://[^\s]+", "[registry]", text)
    text = text.replace("/tmp/project/", "")
    return text[-LOG_LIMIT:].strip()


def explain(phase: str, log: str) -> HTTPException:
    lower = log.lower()
    if "unable to find image" in lower or "no such image" in lower:
        return HTTPException(503, f"本地缺少构建镜像，请先执行 docker pull {IMAGE}")
    if any(key in lower for key in DOCKER_DOWN):
        return HTTPException(
            503, "无法连接本地 Docker 引擎，请确认 Docker 已启动且当前用户可访问"
        )
    if phase == "install":
        if any(
            key in log for key in ("ERESOLVE", "ETARGET", "E404", "EINVALID", "EUSAGE")
        ):
            return HTTPException(
                422, "依赖安装失败，请检查 package.json 包名、版本和兼容性"
            )
        return HTTPException(503, "依赖安装失败，请检查 npm 仓库连接和构建日志")
    lines = log.splitlines()
    hint = next(
        (
            line
            for line in lines
            if re.search(
                r"failed to resolve|could not resolve|cannot find|syntaxerror"
                r"|src/.*\.(vue|js|css)|\[vite:|error:",
                line,
                re.I,
            )
            and "error during build" not in line.lower()
        ),
        "",
    )
    return HTTPException(
        422,
        "Vue 编译失败，" + (hint.strip()[:220] or "请检查组件语法、依赖及入口配置"),
    )


async def cleanup(*args):
    try:
        proc = await asyncio.create_subprocess_exec(
            "docker",
            *args,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            await asyncio.wait_for(proc.wait(), 10)
        except TimeoutError:
            proc.kill()
            await proc.wait()
    except OSError:
        logger.warning("Docker cleanup unavailable")


async def drain(stream, limit, tail=False):
    data = bytearray()
    while True:
        chunk = await stream.read(65536)
        if not chunk:
            break
        if tail:
            data.extend(chunk)
            if len(data) > limit:
                del data[:-limit]
        elif len(data) < limit:
            data.extend(chunk[: limit - len(data)])
    return bytes(data)


async def container(args, payload, timeout):
    name = "byu-build-" + uuid4().hex
    proc = await asyncio.create_subprocess_exec(
        "docker",
        "run",
        "--rm",
        "-i",
        "--name",
        name,
        *COMMON,
        *args,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout = asyncio.create_task(drain(proc.stdout, MAX_DIST * 2))
    stderr = asyncio.create_task(drain(proc.stderr, LOG_LIMIT * 2, True))
    try:
        async with asyncio.timeout(timeout):
            try:
                proc.stdin.write(json.dumps(payload, ensure_ascii=False).encode())
                await proc.stdin.drain()
            except (ConnectionResetError, BrokenPipeError):
                pass
            finally:
                proc.stdin.close()
            code = await proc.wait()
            return code, await stdout, clean(await stderr)
    finally:
        if proc.returncode is None:
            proc.kill()
            await cleanup("rm", "-f", name)
            await proc.wait()
        await asyncio.gather(stdout, stderr, return_exceptions=True)


async def build_vue(settings: Settings, files: dict[str, str], emit):
    """Return validated dist files and a small build report.

    All output, including logs, is untrusted. Nothing in the project runs on
    the host; the dependency volume is discarded after the attempt.
    """
    volume = "byu-deps-" + uuid4().hex
    phase = "prepare"
    started = monotonic()
    lines: list[str] = []

    def progress(text: str) -> None:
        lines.append(text)
        emit({"event": "build_log", "phase": phase, "text": text})

    def finish(status: str, **info) -> dict:
        result = {
            "status": status,
            "phase": phase,
            "durationMs": round((monotonic() - started) * 1000),
            "log": "\n".join(lines)[-2 * LOG_LIMIT :],
            **info,
        }
        emit({"event": "build_completed", "build_status": status, "result": result})
        return result

    try:
        manifest = package(files)
        registry = settings.vue_npm_registry
        if (
            registry.username
            or registry.password
            or registry.query
            or registry.fragment
        ):
            raise HTTPException(503, "请配置不含凭证的 npm 仓库地址")
        phase = "install"
        progress("npm install · 正在安装依赖")
        code, _, log = await container(
            [
                "--mount",
                f"type=volume,src={volume},dst=/project",
                "--mount",
                f"type=volume,src={CACHE},dst=/cache",
                "-w",
                "/project",
                IMAGE,
                "sh",
                "-c",
                "cat > package.json && npm install --cache=/cache --prefer-offline"
                " --ignore-scripts --no-audit --no-fund --fetch-retries=1"
                ' --registry="$1" >&2',
                "install",
                str(registry),
            ],
            manifest,
            settings.vue_install_timeout,
        )
        if log:
            progress(log)
        if code:
            raise explain(phase, log)

        phase = "build"
        progress("npm run build · 正在编译 Vue 工程")
        code, output, log = await container(
            [
                "--network=none",
                "--user=node",
                "--env=HOME=/tmp",
                "--env=npm_config_ignore_scripts=true",
                "--mount",
                f"type=volume,src={volume},dst=/deps,readonly",
                IMAGE,
                "node",
                "-e",
                Path(__file__).with_name("vue_build.cjs").read_text("utf-8"),
            ],
            files,
            settings.vue_build_timeout,
        )
        if log:
            progress(log)
        if code:
            raise explain(phase, log)

        phase = "validate"
        try:
            dist = json.loads(output)
            validate_dist(dist)
        except (ValueError, TypeError, RecursionError, AttributeError):
            raise HTTPException(
                422, "dist 产物不完整或无效，请检查入口和资源路径"
            ) from None
        size = sum(len(text.encode()) for text in dist.values())
        progress(f"dist 校验通过 · {len(dist)} 个文件 · {size} 字节")
        return dist, finish("built", fileCount=len(dist), size=size)
    except (HTTPException, TimeoutError, OSError) as exc:
        cause: BaseException | None = None
        if isinstance(exc, TimeoutError):
            detail = "依赖安装超时" if phase == "install" else "Vue 编译超时"
            error = HTTPException(504, detail)
            cause = exc
        elif isinstance(exc, OSError):
            error = HTTPException(503, "Docker 不可用，请检查本地引擎与构建镜像")
            cause = exc
        else:
            error = exc
        finish("failed", message=error.detail)
        raise error from cause
    except Exception:
        logger.exception("Unexpected Vue build failure")
        error = HTTPException(500, "Vue 构建服务内部错误")
        finish("failed", message=error.detail)
        raise error from None
    finally:
        if phase != "prepare":
            await cleanup("volume", "rm", volume)
