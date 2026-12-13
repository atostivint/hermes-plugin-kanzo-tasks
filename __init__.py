"""Kanzo task tools with per-project capability gates.

The gate lives in code: no project entry, no capability. Refusals are returned
to the model as tool results, never left as a rule in a prompt.
"""
import fcntl, os, re, subprocess
from pathlib import Path

from . import kanzo_client, policy

DEFAULT_URL = ""
LOCK = Path("/var/lib/hermes-agent/.hermes/kanzo-dispatch.lock")
HERMES = "/opt/hermes-agent/venv/bin/hermes"


def _state(ctx):
    projects = policy.parse_projects(ctx.get_config("projects", []))
    default = ctx.get_config("default_project", "") or ""
    dispatch = policy.parse_dispatch(ctx.get_config("dispatch_projects", []))
    timeout = int(ctx.get_config("dispatch_timeout", 900) or 900)
    url = ctx.get_config("board_url", DEFAULT_URL) or DEFAULT_URL
    return projects, default, dispatch, timeout, url


def _refuse(slug, cap, projects):
    if not slug:
        names = ", ".join(policy.visible_slugs(projects)) or "none"
        return ("REFUSED: project is not enabled. Enabled with '" + cap +
                "': " + names)
    return ("REFUSED: project '" + slug + "' does not have '" + cap +
            "' capability.")


def _find_project(projects, slug, task_id, cap):
    """Resolve a task id to an enabled project, or return ''."""
    prefix = str(task_id or "").split("#", 1)[0]
    if prefix and slug and prefix != slug and not (
            slug.startswith(prefix) or prefix.startswith(slug)):
        return ""  # id names another project than the one requested
    if slug and policy.allowed(projects, slug, cap):
        return slug
    known = policy.visible_slugs(projects)
    for candidate in known:
        if candidate == prefix or candidate.startswith(prefix):
            if policy.allowed(projects, candidate, cap):
                return candidate
    return ""


def _call(ctx, name, args):
    _, _, _, _, url = _state(ctx)
    if not url:
        return "ERROR: board_url is not configured"
    try:
        return kanzo_client.call_tool(url, name, args)
    except Exception as exc:
        return "ERROR: " + str(exc)[:300]


def _register(ctx, name, description, properties, required, handler, emoji):
    schema = {"name": name, "description": description,
              "parameters": {"type": "object", "properties": properties,
                             "required": required}}
    ctx.register_tool(name=name, toolset="kanzo", schema=schema,
                      handler=handler, description=description, emoji=emoji)


def register(ctx):
    def projects_tool(args, **kwargs):
        projects, _, _, _, _ = _state(ctx)
        return "Enabled projects: " + (", ".join(policy.visible_slugs(projects)) or "none")

    def list_tool(args, **kwargs):
        projects, default, _, _, _ = _state(ctx)
        slug = policy.resolve_project(projects, args.get("project"), default)
        if not policy.allowed(projects, slug, "read"):
            return _refuse(slug, "read", projects)
        payload = {"project": slug}
        for key in ("filter", "status"):
            if args.get(key):
                payload[key] = args[key]
        return _call(ctx, "list_tasks", payload)

    def get_tool(args, **kwargs):
        projects, default, _, _, _ = _state(ctx)
        slug = _find_project(projects, args.get("project") or default,
                             args.get("id"), "read")
        if not slug:
            return _refuse(slug, "read", projects)
        return _call(ctx, "get_task", {"id": args.get("id", ""), "project": slug})

    def create_tool(args, **kwargs):
        projects, default, _, _, _ = _state(ctx)
        slug = policy.resolve_project(projects, args.get("project"), default)
        if not policy.allowed(projects, slug, "create"):
            return _refuse(slug, "create", projects)
        payload = {"project": slug, "title": args.get("title", "")}
        for key in ("description", "tags", "priority", "status", "waits_on", "human"):
            if key in args:
                payload[key] = args[key]
        return _call(ctx, "create_task", payload)

    def comment_tool(args, **kwargs):
        projects, default, _, _, _ = _state(ctx)
        slug = _find_project(projects, args.get("project") or default,
                             args.get("id"), "comment")
        if not slug:
            return _refuse(slug, "comment", projects)
        payload = {"id": args.get("id", ""), "body": args.get("body", "")}
        if args.get("author"):
            payload["author"] = args["author"]
        return _call(ctx, "add_comment", payload)

    def update_tool(args, **kwargs):
        projects, default, _, _, _ = _state(ctx)
        slug = _find_project(projects, args.get("project") or default,
                             args.get("id"), "update")
        if not slug:
            return _refuse(slug, "update", projects)
        payload = {"id": args.get("id", "")}
        for key in ("status", "priority", "tags", "comment", "escalated", "url",
                    "description", "title", "human"):
            if key in args:
                payload[key] = args[key]
        return _call(ctx, "update_task", payload)

    def _dispatch_slug(projects, dispatch, requested, default):
        slug = policy.resolve_project(projects, requested, default)
        return slug if slug in dispatch else ""

    def next_tool(args, **kwargs):
        projects, default, dispatch, _, _ = _state(ctx)
        slug = _dispatch_slug(projects, dispatch, args.get("project"), default)
        if not slug:
            return ("REFUSED: project is not dispatchable. Dispatchable projects: " +
                    (", ".join(sorted(dispatch)) or "none"))
        payload = {"project": slug}
        if args.get("filter"):
            payload["filter"] = args["filter"]
        return _call(ctx, "next_task", payload)

    def run_tool(args, **kwargs):
        projects, default, dispatch, timeout, _ = _state(ctx)
        slug = _dispatch_slug(projects, dispatch, args.get("project"), default)
        if not slug:
            return ("REFUSED: project is not dispatchable. Dispatchable projects: " +
                    (", ".join(sorted(dispatch)) or "none"))
        payload = {"project": slug}
        if args.get("filter"):
            payload["filter"] = args["filter"]
        claimed = _call(ctx, "next_task", payload)
        if claimed.startswith("ERROR:") or not claimed.strip() or "no task" in claimed.lower():
            return claimed or "no_task"
        found = re.search(r"\b([a-z0-9][a-z0-9-]*#\d+)\b", claimed, re.I)
        if not found:
            return "no_task: " + claimed[:200]
        task_id = found.group(1)
        LOCK.parent.mkdir(parents=True, exist_ok=True)
        with LOCK.open("a+") as fh:
            try:
                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return "worker_busy"
            model, provider = dispatch[slug]
            env = dict(os.environ)
            env.update(HOME="/var/lib/hermes-agent",
                       HERMES_HOME="/var/lib/hermes-agent/.hermes",
                       PATH="/opt/hermes-agent/venv/bin:/usr/local/bin:" + env.get("PATH", ""))
            argv = [HERMES, "-p", "default", "chat", "-Q", "--oneshot"]
            if model:
                argv += ["-m", model]
            if provider:
                argv += ["--provider", provider]
            argv += ["-q", claimed[:8000]]
            label = "@".join(x for x in (model, provider) if x) or "profile-default"
            try:
                result = subprocess.run(argv, capture_output=True, text=True,
                                        env=env, timeout=timeout)
                ok = result.returncode == 0
                comment = ("Completed: " + ("yes" if ok else "no, exit " + str(result.returncode)) +
                           "\nModel: " + label +
                           "\nRemaining: verify the artifact independently.\nNext step: " +
                           (result.stdout or result.stderr)[-800:])
            except Exception as exc:
                ok = False
                comment = "Worker failed: " + str(exc)[:500]
            _call(ctx, "update_task", {"id": task_id, "status": "review",
                                       "comment": comment[:16000], "escalated": not ok})
            return "worker_done " + task_id + " model=" + label

    _register(ctx, "kanzo_projects", "List the Kanzo projects enabled for this agent.",
              {}, [], projects_tool, "📋")
    _register(ctx, "kanzo_list", "List tasks in one enabled Kanzo project.",
              {"project": {"type": "string"}, "filter": {"type": "string"},
               "status": {"type": "string"}}, [], list_tool, "📋")
    _register(ctx, "kanzo_get", "Show one Kanzo task with its comments.",
              {"id": {"type": "string"}, "project": {"type": "string"}},
              ["id"], get_tool, "🔍")
    _register(ctx, "kanzo_create", "Create a task in an enabled Kanzo project.",
              {"project": {"type": "string"}, "title": {"type": "string"},
               "description": {"type": "string"}, "tags": {"type": "string"},
               "priority": {"type": "string"}, "status": {"type": "string"},
               "waits_on": {"type": "string"}, "human": {"type": "boolean"}},
              ["title"], create_tool, "➕")
    _register(ctx, "kanzo_comment", "Comment on a task in an enabled project.",
              {"id": {"type": "string"}, "body": {"type": "string"},
               "project": {"type": "string"}, "author": {"type": "string"}},
              ["id", "body"], comment_tool, "💬")
    _register(ctx, "kanzo_update", "Change fields of a task in an enabled project.",
              {"id": {"type": "string"}, "project": {"type": "string"},
               "status": {"type": "string"}, "comment": {"type": "string"},
               "priority": {"type": "string"}, "tags": {"type": "string"},
               "escalated": {"type": "boolean"}, "url": {"type": "string"}},
              ["id"], update_tool, "✏️")
    _register(ctx, "kanzo_next", "Claim the top todo task in a dispatch-enabled project.",
              {"project": {"type": "string"}, "filter": {"type": "string"}},
              [], next_tool, "▶")
    _register(ctx, "kanzo_run", "Claim one task and run a worker with the project's configured model.",
              {"project": {"type": "string"}, "filter": {"type": "string"}},
              [], run_tool, "🚀")
