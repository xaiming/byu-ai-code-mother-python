"""Request-local LangChain tools. Only verified project text enters the workspace."""

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, ConfigDict

from app.ai.code_parser import (
    InvalidProject,
    check_path,
    validate_files,
    validate_project,
)


class NoArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class DirectoryArgs(NoArgs):
    relativeDirPath: str = ""


class FileArgs(NoArgs):
    relativeFilePath: str


class WriteArgs(FileArgs):
    content: str


class ModifyArgs(FileArgs):
    oldContent: str
    newContent: str


class Workspace:
    def __init__(self, original: dict[str, str]):
        self.original = original
        self.files = original.copy()
        self.read: set[str] = set()
        self.tools = {
            name: StructuredTool.from_function(fn, name=name, args_schema=schema)
            for name, fn, schema in (
                ("readDir", self.list_files, DirectoryArgs),
                ("readFile", self.read_file, FileArgs),
                ("writeFile", self.write, WriteArgs),
                ("modifyFile", self.modify, ModifyArgs),
                ("deleteFile", self.delete, FileArgs),
                ("exit", self.finish, NoArgs),
            )
        }

    def list_files(self, relativeDirPath: str = "") -> str:
        """递归列出当前 Vue 工程指定目录下的文件路径，留空或 . 表示根目录。"""
        if relativeDirPath in ("", "."):
            return "\n".join(sorted(self.files)) or "空工程"
        prefix = relativeDirPath.removesuffix("/") + "/"
        matches = sorted(name for name in self.files if name.startswith(prefix))
        if not matches:
            raise InvalidProject("目录不存在，请使用 readDir 查看根目录")
        return "\n".join(matches)

    def _existing(self, path: str, *, editing: bool = False) -> str:
        check_path(path)
        if path not in self.files:
            raise InvalidProject("文件不存在，请使用 readDir 核对路径")
        if editing and path not in self.read:
            raise InvalidProject("修改、覆盖或删除前请先用 readFile 读取目标文件")
        return self.files[path]

    def read_file(self, relativeFilePath: str) -> str:
        """读取当前工程内一个文件的完整文本，路径相对于工程根目录。"""
        content = self._existing(relativeFilePath)
        self.read.add(relativeFilePath)
        return content

    def write(self, relativeFilePath: str, content: str) -> str:
        """创建文件或完整覆盖已读取的文件，自动创建父目录。"""
        path = relativeFilePath
        if path in {"script.js", "style.css"}:
            raise InvalidProject("Vue 的脚本和样式请放在 src 或 public 下")
        if path in self.files:
            self._existing(path, editing=True)
        validate_files(self.files | {path: content})
        self.files[path] = content
        self.read.add(path)
        return "写入成功"

    def modify(self, relativeFilePath: str, oldContent: str, newContent: str) -> str:
        """精确替换唯一的非空旧片段，新片段可为空。定位失败请重新读取源码。"""
        source = self._existing(relativeFilePath, editing=True)
        start = source.find(oldContent)
        if (
            not oldContent.strip()
            or start < 0
            or source.find(oldContent, start + 1) >= 0
        ):
            self.read.discard(relativeFilePath)
            raise InvalidProject("旧片段无法唯一定位，请重新 readFile 并补充上下文")
        self.write(relativeFilePath, source.replace(oldContent, newContent, 1))
        return "修改成功"

    def delete(self, relativeFilePath: str) -> str:
        """删除当前工程内一个已读取的普通文件，请同步清理引用。"""
        self._existing(relativeFilePath, editing=True)
        del self.files[relativeFilePath]
        self.read.discard(relativeFilePath)
        return "删除成功"

    def finish(self) -> str:
        """完成所有修改后，用一句话简述结果并在最后一轮单独调用，校验工程。"""
        if self.files == self.original:
            raise InvalidProject("未产生文件变化，无需修改时请直接回答")
        validate_project("vue_project", self.files)
        return "工程校验通过"
