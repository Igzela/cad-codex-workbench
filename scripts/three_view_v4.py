"""Pinned V4 part-drawing MCP transport. Keep one session per drawing."""
import json
import os
from pathlib import Path
from queue import Empty, Queue
import subprocess
import sys
from threading import Thread


def command(root, workspace):
    root = Path(root).resolve()
    if not (root / "edition.json").is_file():
        launcher, = root.rglob("run-installed-part-machining.py")
        root = launcher.parent
    meta = json.loads((root / "edition.json").read_bytes())
    if (meta["edition_id"], meta["edition_version"]) != ("manufacturing-part", "1.5.15"):
        raise ValueError("Expected V4 manufacturing-part 1.5.15")
    return [sys.executable, "-B", str(root / "run-installed-part-machining.py"),
            "--workspace", str(workspace.resolve())]


class Session:
    def __init__(self, root, workspace):
        self.cmd = command(root, workspace)
        self.workspace = workspace
        self.queue = Queue()
        self.seq = 0

    def __enter__(self):
        self.proc = subprocess.Popen(self.cmd, cwd=self.workspace, stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, encoding="utf-8", env=dict(os.environ, PYTHONUTF8="1"))
        Thread(target=self._read, daemon=True).start()
        try:
            self.request("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                         "clientInfo": {"name": "cad-codex-workbench", "version": "1.0"}})
            self._send({"method": "notifications/initialized"})
            self.tools = {t["name"]: t for t in self.request("tools/list", {})["tools"]}
            return self
        except BaseException:
            self.__exit__()
            raise

    def _read(self):
        try:
            for line in self.proc.stdout:
                self.queue.put(line)
        finally:
            self.queue.put(None)

    def _send(self, data):
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", **data}) + "\n")
        self.proc.stdin.flush()

    def request(self, method, params):
        self.seq += 1
        self._send({"id": self.seq, "method": method, "params": params})
        while True:
            try:
                line = self.queue.get(timeout=300)
            except Empty as exc:
                raise TimeoutError(f"MCP timeout: {method}") from exc
            if line is None:
                raise RuntimeError("V4 closed its stream. Check installation, fonts and stderr.")
            data = json.loads(line)
            if data.get("method") == "ping":
                self._send({"id": data["id"], "result": {}})
                continue
            if data.get("id") != self.seq:
                continue
            if "error" in data:
                raise RuntimeError(str(data["error"]))
            return data["result"]

    def call(self, name, **arguments):
        if name not in self.tools:
            raise ValueError(f"Missing V4 tool: {name}")
        reply = self.request("tools/call", {"name": name, "arguments": arguments})
        if reply.get("isError"):
            raise RuntimeError(str(reply["content"])[:1000])
        return reply.get("structuredContent") or json.loads(reply["content"][0]["text"])

    def __exit__(self, *args):
        self.proc.stdin.close()
        try:
            self.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        self.proc.stdout.close()
