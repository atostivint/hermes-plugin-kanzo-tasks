"""Gating tests for kanzo-tasks. No network, no live config."""
import importlib.util, json, sys, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import policy

p = policy.parse_projects(["el-iris-skills:read,create,comment",
                           "bad-row", "at-rouedad-infra:read"])
assert set(p) == {"el-iris-skills", "at-rouedad-infra"}
assert policy.allowed(p, "el-iris-skills", "create")
d = policy.parse_dispatch(["el-iris-skills:hy4-flash@opencode-go", "bad"])
assert d == {"el-iris-skills": ("hy4-flash", "opencode-go")}
assert policy.parse_dispatch(["iris-agent:default@default"]) == {"iris-agent": (None, None)}

spec = importlib.util.spec_from_file_location(
    "kanzo_tasks", HERE / "__init__.py", submodule_search_locations=[str(HERE)])
mod = importlib.util.module_from_spec(spec)
sys.modules["kanzo_tasks"] = mod
spec.loader.exec_module(mod)


class Ctx:
    config = {"projects": ["el-iris-skills:read,create,comment"],
              "default_project": "el-iris-skills",
              "dispatch_projects": ["el-iris-skills:hy4-flash@opencode-go"],
              "dispatch_timeout": 5, "board_url": "http://unused"}

    def get_config(self, key, default):
        return self.config.get(key, default)

    def register_tool(self, **kwargs):
        tools[kwargs["name"]] = kwargs


tools = {}
ctx = Ctx()
mod.register(ctx)
assert len(tools) == 8
assert all(t["toolset"] == "kanzo" for t in tools.values())

calls = []


def fake_call(url, name, args=None):
    calls.append((name, args))
    if name == "next_task":
        return "el-iris-skills#7 [auto] Audit cron failures"
    return "ok"


mod.kanzo_client.call_tool = fake_call
h = {name: t["handler"] for name, t in tools.items()}

assert "el-iris-skills" in h["kanzo_projects"]({})
assert h["kanzo_list"]({}) == "ok"
assert h["kanzo_create"]({"title": "test"}) == "ok"
assert h["kanzo_comment"]({"id": "el-iris-skills#1", "body": "hi"}) == "ok"
assert h["kanzo_get"]({"id": "at-rouedad-infra#1"}).startswith("REFUSED")
assert h["kanzo_update"]({"id": "el-iris-skills#1", "status": "review"}).startswith("REFUSED")

h["kanzo_next"]({})
assert calls[-1][0] == "next_task"
mod.LOCK = Path(tempfile.mkdtemp()) / "worker.lock"
seen = {}


def fake_run(argv, **kwargs):
    seen["argv"] = argv
    seen["timeout"] = kwargs.get("timeout")
    return type("R", (), {"returncode": 0, "stdout": "done", "stderr": ""})()


mod.subprocess.run = fake_run
assert h["kanzo_run"]({}).startswith("worker_done el-iris-skills#7")
assert seen["argv"][seen["argv"].index("-m") + 1] == "hy4-flash"
assert seen["argv"][seen["argv"].index("--provider") + 1] == "opencode-go"
assert seen["timeout"] == 5
assert calls[-1][0] == "update_task" and calls[-1][1]["status"] == "review"

Ctx.config["projects"] = ["iris-agent:read,create,comment"]
Ctx.config["default_project"] = "iris-agent"
Ctx.config["dispatch_projects"] = ["iris-agent:default@default"]
assert h["kanzo_run"]({}).endswith("model=profile-default")
assert "-m" not in seen["argv"] and "--provider" not in seen["argv"]

Ctx.config["dispatch_projects"] = []
assert h["kanzo_run"]({}).startswith("REFUSED")
assert h["kanzo_next"]({}).startswith("REFUSED")

mod.kanzo_client.call_tool = lambda url, name, args=None: "Nothing in todo for iris-agent."
Ctx.config["dispatch_projects"] = ["iris-agent:default@default"]
assert h["kanzo_run"]({}).startswith("no_task:")
print(json.dumps({"ok": True, "tools": sorted(tools), "model": "hy4-flash@opencode-go"}))
