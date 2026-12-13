"""Minimal Kanzo MCP client over streamable HTTP. Standard library only."""
import json, urllib.request


def _post(url, payload, session=None):
    headers = {"Content-Type": "application/json",
               "Accept": "application/json, text/event-stream"}
    if session:
        headers["Mcp-Session-Id"] = session
    req = urllib.request.Request(url, data=json.dumps(payload).encode(),
                                 headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=15) as response:
        return response.headers.get("Mcp-Session-Id"), response.read().decode("utf-8")


def _payload(text):
    for line in text.splitlines():
        if line.startswith("data: "):
            raw = line[6:].strip()
            if raw and raw != "[DONE]":
                try:
                    return json.loads(raw)
                except ValueError:
                    continue
    raise RuntimeError("no JSON payload in Kanzo response")


def call_tool(url, name, arguments=None):
    session, _ = _post(url, {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                             "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                                        "clientInfo": {"name": "kanzo-tasks-plugin",
                                                       "version": "0.1.0"}}})
    if not session:
        raise RuntimeError("Kanzo did not return a session id")
    _, text = _post(url, {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                          "params": {"name": name, "arguments": arguments or {}}}, session)
    data = _payload(text)
    if "error" in data:
        raise RuntimeError(str(data["error"])[:300])
    parts = data.get("result", {}).get("content") or []
    return "\n".join(str(p.get("text", "")) for p in parts if isinstance(p, dict)) or "ok"
