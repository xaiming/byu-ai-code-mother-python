"""Incremental Markdown file protocol for the three generation prompts."""

import json
import posixpath
import re
from html.parser import HTMLParser
from pathlib import PurePosixPath

from app.schemas import CodeType

MAX_BYTES = 512 * 1024
MAX_FILES = 29
MULTI = ("index.html", "style.css", "script.js")
VUE_CORE = {
    "index.html",
    "package.json",
    "vite.config.js",
    "src/main.js",
    "src/App.vue",
    "src/router/index.js",
}
VUE_EXTENSIONS = {".js", ".vue", ".css", ".json", ".svg"}
FENCE = re.compile(r"^(`{3,}|~{3,})\s*([\w+-]*)\s*$")
RESERVED = re.compile(r"^(con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³])$", re.I)


class InvalidProject(ValueError):
    """Safe to display to the requester. Do not include model content or disk paths."""


def check_path(path: str) -> None:
    parts = path.split("/")
    if len(path) > 160 or len(parts) > 8:
        raise InvalidProject("文件路径过长")
    for part in parts:
        if (
            not re.fullmatch(r"[\w@-][\w@.-]{0,63}", part)
            or part.endswith(".")
            or RESERVED.fullmatch(part.split(".")[0])
            or part.casefold() == "node_modules"
        ):
            raise InvalidProject("文件路径不合法")
    if path not in VUE_CORE | set(MULTI) and (
        parts[0] not in {"src", "public"}
        or PurePosixPath(path).suffix not in VUE_EXTENSIONS
    ):
        raise InvalidProject("文件不在允许的工程范围内")


class Entry(HTMLParser):
    def __init__(self):
        super().__init__()
        self.styles = set()
        self.scripts = set()

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if (
            tag == "link"
            and "stylesheet" in (attributes.get("rel") or "").lower().split()
        ):
            self.styles.add(attributes.get("href"))
        if tag == "script":
            self.scripts.add(attributes.get("src"))


def check_vue_imports(files: dict[str, str]) -> None:
    # Check literal relative and @ imports. Do not evaluate generated JavaScript.
    imports = re.compile(
        r"""(?:\bfrom\s*|\bimport\s*(?:\(\s*)?)['"]((?:\.\.?/|@/|/src/)[^'"]+)['"]"""
    )
    for name, text in files.items():
        if not name.endswith((".vue", ".js")):
            continue
        for spec in imports.findall(text):
            spec = spec.split("?")[0]
            if spec.startswith("@/"):
                relative = "src/" + spec[2:]
            elif spec.startswith("/src/"):
                relative = spec[1:]
            else:
                relative = posixpath.join(posixpath.dirname(name), spec)
            path = posixpath.normpath(relative)
            if not any(
                path + suffix in files
                for suffix in ("", ".js", ".json", "/index.js", "/index.json")
            ):
                raise InvalidProject("Vue 工程引用了未生成的本地文件")


def validate_files(files: dict[str, str]) -> None:
    """Check a partial tree before accepting a change, including Windows aliases."""
    if (
        not 1 <= len(files) <= MAX_FILES
        or sum(len(v.encode()) for v in files.values()) > MAX_BYTES
    ):
        raise InvalidProject("文件数量或项目大小超出限制")
    names = set()
    directories = {}
    for name, content in files.items():
        check_path(name)
        for parent in PurePosixPath(name).parents:
            key = str(parent).casefold()
            if directories.setdefault(key, parent) != parent:
                raise InvalidProject("目录名的大小写不一致")
        if name.casefold() in names or not content.strip() or "\0" in content:
            raise InvalidProject("文件重复、为空或包含无效字符")
        names.add(name.casefold())
    if names.intersection(directories):
        raise InvalidProject("文件和目录不能同名")


def validate_project(mode: CodeType, files: dict[str, str]) -> None:
    validate_files(files)
    html = files.get("index.html", "")
    if not re.search(r"<html\b", html, re.I) or not re.search(
        r"</html\s*>", html, re.I
    ):
        raise InvalidProject("缺少完整的 index.html")
    if mode == "html":
        if set(files) != {"index.html"}:
            raise InvalidProject("单文件模式只允许 index.html")
        return
    entry = Entry()
    entry.feed(html)
    if mode == "multi_file":
        if set(files) != set(MULTI):
            raise InvalidProject("必须完整生成 index.html、style.css 和 script.js")
        if not (
            entry.styles & {"style.css", "./style.css"}
            and entry.scripts & {"script.js", "./script.js"}
        ):
            raise InvalidProject("入口未正确引用 style.css 或 script.js")
        return
    if mode != "vue_project" or not VUE_CORE.issubset(files):
        raise InvalidProject("Vue 工程缺少入口、配置、根组件或路由文件")
    if not entry.scripts & {"/src/main.js", "./src/main.js", "src/main.js"}:
        raise InvalidProject("Vue 入口未正确引用 src/main.js")
    try:
        pkg = json.loads(files["package.json"])
        deps = {**pkg["dependencies"], **pkg.get("devDependencies", {})}
        scripts = pkg["scripts"]
        if not {"vue", "vue-router", "vite", "@vitejs/plugin-vue"}.issubset(
            deps
        ) or not (scripts.get("build") and scripts.get("dev")):
            raise InvalidProject("Vue 工程依赖或脚本不完整")
    except (KeyError, TypeError, AttributeError, json.JSONDecodeError) as exc:
        raise InvalidProject("package.json 格式或内容不正确") from exc
    if "createWebHashHistory" not in files["src/router/index.js"]:
        raise InvalidProject("Vue 路由需要使用哈希模式")
    check_vue_imports(files)


class FileStream:
    """Only hold back incomplete headers and potential closing fences."""

    def __init__(self, mode: CodeType):
        self.mode = mode
        self.files: dict[str, str] = {}
        self.path = ""
        self.header = ""
        self.fence = ""
        self.buffer = ""
        self.continued = False
        self.notes: list[str] = []
        self.answer_mode: bool | None = None
        self.size = 0

    def _open(self, language: str) -> str:
        if self.mode == "html":
            if language not in {"html", ""} or self.files:
                raise InvalidProject("请返回一个完整的 HTML 代码块")
            return "index.html"
        path = self.header.lstrip("# ").strip("*` ").removeprefix("./")
        if self.mode == "vue_project" and path in {"style.css", "script.js"}:
            raise InvalidProject("Vue 工程的样式和脚本应放在 src 或 public 下")
        if self.mode == "multi_file":
            index = len(self.files)
            if (
                index >= len(MULTI)
                or path != MULTI[index]
                or language not in ({"html"}, {"css"}, {"js", "javascript"})[index]
            ):
                raise InvalidProject("多文件名称、顺序或语言标签错误")
        check_path(path)
        if path in self.files or len(self.files) >= MAX_FILES:
            raise InvalidProject("文件重复或数量超出限制")
        return path

    def _line(self, line: str) -> list[dict]:
        if self.path:
            if not self.continued and line.strip() == self.fence:
                if not self.files[self.path].strip():
                    raise InvalidProject("生成了空文件")
                name, self.path = self.path, ""
                self.header = ""
                return [{"event": "file_end", "path": name}]
            self.continued = not line.endswith("\n")
            self.files[self.path] += line
            return [{"event": "file_delta", "path": self.path, "text": line}]
        match = FENCE.fullmatch(line.strip())
        if match:
            self.path = self._open(match[2].lower())
            self.files[self.path] = ""
            self.fence = match[1]
            self.continued = False
            return [{"event": "file_start", "path": self.path}]
        if line.strip():
            self.header = line.strip()
        self.notes.append(line)
        return []

    def feed(self, text: str) -> list[dict]:
        self.size += len(text.encode())
        if self.size > MAX_BYTES:
            raise InvalidProject("模型输出超过大小限制")
        # Wait across chunk boundaries until the answer-only marker is unambiguous.
        events = []
        if self.answer_mode is None:
            prefix = (self.buffer + text).lstrip()
            if prefix.startswith("【仅回答】"):
                self.answer_mode = True
                text = prefix.removeprefix("【仅回答】")
                self.buffer = "【仅回答】"
            elif not "【仅回答】".startswith(prefix):
                self.answer_mode = False
        if self.answer_mode and text:
            events.append({"event": "answer_delta", "text": text})
        lines = (self.buffer + text).split("\n")
        self.buffer = lines.pop()
        for line in lines:
            events.extend(self._line(line + "\n"))
        if (
            self.path
            and self.buffer
            and (self.continued or not self.fence.startswith(self.buffer.strip()))
        ):
            events.extend(self._line(self.buffer))
            self.buffer = ""
        return events

    def finish(self) -> list[dict]:
        events = self._line(self.buffer) if self.buffer else []
        self.buffer = ""
        if self.path:
            raise InvalidProject("文件代码块未闭合，未保存本次生成")
        if self.files and self.mode == "vue_project" and self.header:
            raise InvalidProject("最后一个文件后有未解析的内容，未保存本次生成")
        return events

    def answer(self) -> str | None:
        note = "".join(self.notes).strip()
        answer_only = note.startswith("【仅回答】")
        if self.files:
            if answer_only:
                raise InvalidProject("仅回答模式不能同时修改文件")
            return None
        answer = note.removeprefix("【仅回答】").strip()
        if answer and (self.mode == "html" or answer_only):
            if self.mode == "html" and re.search(r"<html\b", answer, re.I):
                raise InvalidProject("请使用完整的 HTML 代码块")
            return answer
        raise InvalidProject("模型没有返回可保存的代码块")
