import json
import os

import pytest
from fastapi import HTTPException

from app.core.config import Settings
from app.services import vue_builder as vue
from tests.helpers import DIST
from tests.test_codegen import VUE


@pytest.mark.parametrize(
    "name",
    [
        "../outside.js",
        "..\\x.js",
        "assets/CON.js",
        "assets/cmd.exe",
        "/x.css",
        "assets/node.js:stream",
    ],
)
def test_dist_boundary(name):
    with pytest.raises(ValueError):
        vue.validate_dist({**DIST, name: "x"})


@pytest.mark.parametrize(
    "bad",
    [
        {},
        {"index.html": "<html></html>"},
        {"index.html": DIST["index.html"]},
        {**DIST, "assets/main.js": " "},
        {**DIST, "assets/main.js": "a" * (vue.MAX_DIST + 1)},
    ],
)
def test_dist_requires_complete_assets(bad):
    with pytest.raises(ValueError):
        vue.validate_dist(bad)


def test_dist_accepts_inline_entry_and_hashed_names():
    vue.validate_dist(
        {
            "index.html": (
                "<html><body><script type='module'>window.ready = true</script>"
                "</body></html>"
            )
        }
    )
    vue.validate_dist({**DIST, "assets/index-5e246da2.js": "export default 1"})


def test_install_manifest_no_scripts_or_arbitrary_urls():
    package = json.loads(VUE["package.json"])
    package["scripts"]["postinstall"] = "unexpected"
    clean = vue.package({**VUE, "package.json": json.dumps(package)})
    assert "scripts" not in clean and "vue" in clean["dependencies"]
    for spec in ("file:../other", "https://invalid.test/package", "git+ssh://invalid"):
        package["dependencies"]["vue"] = spec
        with pytest.raises(HTTPException) as error:
            vue.package({**VUE, "package.json": json.dumps(package)})
        assert error.value.status_code == 422
    package["dependencies"]["vue"] = "^3.3.4"
    with pytest.raises(HTTPException) as error:
        vue.package({**VUE, "package.json": json.dumps(package), "src/main.js": ""})
    assert error.value.status_code == 422
    package["scripts"]["build"] = "rm -rf /"
    with pytest.raises(HTTPException):
        vue.package({**VUE, "package.json": json.dumps(package)})


def test_build_logs_are_cleaned_and_explain_failures():
    log = vue.clean(
        b"\x1b[31mError\x1b[0m https://registry.example/token\r\n"
        b"\x00 /tmp/project/src/App.vue"
    )
    assert "\x1b" not in log and "token" not in log and "\x00" not in log
    assert "[registry]" in log and "src/App.vue" in log

    missing = vue.explain(
        "install", "Unable to find image 'node:22-bookworm-slim' locally"
    )
    assert missing.status_code == 503 and vue.IMAGE in missing.detail
    down = vue.explain(
        "build", "Cannot connect to the Docker daemon at npipe:////./pipe/x"
    )
    assert down.status_code == 503 and "Docker" in down.detail
    deps = vue.explain("install", "npm error code ERESOLVE\ncould not resolve")
    assert deps.status_code == 422 and "依赖" in deps.detail
    compile_error = vue.explain(
        "build",
        'error during build:\nError: Could not resolve "./App.vue" from "src/main.js"',
    )
    assert compile_error.status_code == 422 and "App.vue" in compile_error.detail


@pytest.mark.anyio
async def test_build_vue_runs_install_then_isolated_build(monkeypatch):
    calls = []

    async def fake_container(args, payload, timeout):
        calls.append((args, payload, timeout))
        if len(calls) == 1:
            return 0, b"", "added 30 packages"
        return 0, json.dumps(DIST).encode(), "vite v4 building for production"

    removed = []

    async def fake_cleanup(*args):
        removed.append(args)

    monkeypatch.setattr(vue, "container", fake_container)
    monkeypatch.setattr(vue, "cleanup", fake_cleanup)
    settings = Settings(_env_file=None, deepseek_api_key=None)
    events = []
    dist, report = await vue.build_vue(settings, VUE.copy(), events.append)
    assert dist == DIST and report["status"] == "built"
    assert report["fileCount"] == len(DIST) and report["size"] > 0
    assert calls[0][1] == vue.package(VUE)
    assert calls[0][2] == settings.vue_install_timeout
    assert "--network=none" in calls[1][0]
    assert calls[1][1] == VUE
    assert calls[1][2] == settings.vue_build_timeout
    assert events[0]["event"] == "build_log"
    assert events[-1]["event"] == "build_completed"
    assert events[-1]["build_status"] == "built"
    assert removed and removed[0][:2] == ("volume", "rm")


@pytest.mark.anyio
async def test_build_vue_reports_install_build_and_timeout_failures(monkeypatch):
    async def noop_cleanup(*args):
        pass

    monkeypatch.setattr(vue, "cleanup", noop_cleanup)
    settings = Settings(_env_file=None, deepseek_api_key=None)

    async def failing(*results):
        async def fake_container(args, payload, timeout):
            outcome = results[min(len(seen), len(results) - 1)]
            seen.append(outcome)
            if isinstance(outcome, BaseException):
                raise outcome
            return outcome

        seen = []
        events = []
        monkeypatch.setattr(vue, "container", fake_container)
        with pytest.raises(HTTPException) as error:
            await vue.build_vue(settings, VUE.copy(), events.append)
        assert seen and events[-1]["event"] == "build_completed"
        assert events[-1]["build_status"] == "failed"
        assert events[-1]["result"]["message"] == error.value.detail
        return error.value

    error = await failing((1, b"", "npm error code ERESOLVE"))
    assert error.status_code == 422 and "依赖" in error.detail

    error = await failing(
        (0, b"", "added"), (1, b"", 'Error: Could not resolve "./missing.vue"')
    )
    assert error.status_code == 422 and "missing.vue" in error.detail

    error = await failing((0, b"", "added"), (0, b"not-json", "built"))
    assert error.status_code == 422 and "dist" in error.detail

    error = await failing(TimeoutError())
    assert error.status_code == 504
    assert isinstance(error.__cause__, TimeoutError)


@pytest.mark.anyio
@pytest.mark.integration
@pytest.mark.skipif(
    os.getenv("RUN_DOCKER_BUILD") != "1", reason="requires Docker and npm"
)
async def test_real_docker_vue_build():
    files = {
        **VUE,
        "vite.config.js": (
            "import vue from '@vitejs/plugin-vue'; export default {plugins:[vue()]}"
        ),
        "src/main.js": (
            "import {createApp} from 'vue'; import App from './App.vue'; "
            "createApp(App).mount('#app')"
        ),
        "src/App.vue": (
            "<template><h1>StageEight</h1></template><style>h1{color:red}</style>"
        ),
        "src/router/index.js": (
            "import {createWebHashHistory} from 'vue-router';"
            "export default createWebHashHistory()"
        ),
    }
    logs = []
    dist, report = await vue.build_vue(Settings(), files, logs.append)
    assert report["status"] == "built" and "npm install" in report["log"]
    assert "StageEight" in "".join(dist.values())
    assert "src/main.js" not in dist["index.html"]
    assert "index.html" in dist and len(dist) >= 2
    with pytest.raises(HTTPException) as err:
        await vue.build_vue(
            Settings(),
            {**files, "src/App.vue": "<template><div></template>"},
            logs.append,
        )
    assert err.value.status_code == 422
    assert "App.vue" in logs[-1]["result"]["log"]
