"""Exercise the build123d-mcp server against a generated STEP file.

The server is an existing headless MCP process (stdio). This script does not
reimplement the CAD kernel. It speaks newline-delimited JSON-RPC, which is the
stdio framing used by build123d-mcp 0.3.x and the MCP Python SDK 2.x, imports
the STEP, and asks the server to measure and render. Results go to
``outputs/mcp_feedback.json``.

Requires ``build123d-mcp`` on PATH, or ``uv`` so the script can run
``uv tool run --python 3.12 build123d-mcp@latest``.
"""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import sys


REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from cadquery.scripts.generate_step import generate_step


PROTOCOL_VERSION = "2024-11-05"
STEP_PATH = REPO_ROOT / "outputs" / "housing_v1.step"
REPORT_PATH = REPO_ROOT / "outputs" / "mcp_feedback.json"
RENDER_PATH = REPO_ROOT / "outputs" / "mcp_housing_v1_iso.png"


def _server_command() -> list[str]:
    local = shutil.which("build123d-mcp")
    if local:
        return [local]
    uv = shutil.which("uv")
    if uv:
        return [uv, "tool", "run", "--python", "3.12", "build123d-mcp@latest"]
    raise RuntimeError(
        "build123d-mcp is not on PATH and uv is not installed. "
        "Install uv, then run: uv tool run --python 3.12 build123d-mcp@latest --version"
    )


class McpStdio:
    def __init__(self, command: list[str]) -> None:
        self.command = command
        self.process = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self._next_id = 1

    def close(self) -> str:
        if self.process.stdin:
            self.process.stdin.close()
        try:
            self.process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait(timeout=5)
        stderr = ""
        if self.process.stderr:
            stderr = self.process.stderr.read().decode("utf-8", errors="replace")
        return stderr

    def request(self, method: str, params: dict | None = None, timeout: float = 180.0) -> dict:
        message_id = self._next_id
        self._next_id += 1
        payload = {"jsonrpc": "2.0", "id": message_id, "method": method}
        if params is not None:
            payload["params"] = params
        self._send(payload)
        while True:
            message = self._read(timeout)
            if message.get("id") == message_id:
                return message

    def notify(self, method: str, params: dict | None = None) -> None:
        payload = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            payload["params"] = params
        self._send(payload)

    def _send(self, payload: dict) -> None:
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8") + b"\n"
        assert self.process.stdin is not None
        self.process.stdin.write(body)
        self.process.stdin.flush()

    def _read(self, timeout: float) -> dict:
        assert self.process.stdout is not None
        import select

        ready, _, _ = select.select([self.process.stdout], [], [], timeout)
        if not ready:
            raise TimeoutError(f"MCP server produced no message within {timeout:.0f}s")
        line = self.process.stdout.readline()
        if not line:
            raise EOFError("MCP server closed stdout")
        return json.loads(line.decode("utf-8"))


def _tool_text(response: dict) -> str:
    if "error" in response:
        return json.dumps(response["error"])
    result = response.get("result", {})
    if isinstance(result, dict) and result.get("isError"):
        return json.dumps(result)
    content = result.get("content", []) if isinstance(result, dict) else []
    texts = [item.get("text", "") for item in content if isinstance(item, dict)]
    return "\n".join(texts) if texts else json.dumps(result)


def exercise(step_path: Path = STEP_PATH, report_path: Path = REPORT_PATH) -> dict:
    if not step_path.exists():
        generate_step(output_path=step_path)
    command = _server_command()
    client = McpStdio(command)
    report: dict = {"server_command": command, "step": str(step_path)}
    try:
        init = client.request(
            "initialize",
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "cad-codex-workbench", "version": "0.1"},
            },
        )
        report["initialize"] = init.get("result", init)
        client.notify("notifications/initialized")
        calls = [
            ("health_check", {}),
            ("import_cad_file", {"path": str(step_path.resolve()), "name": "housing_v1"}),
            ("measure", {"object_name": "housing_v1"}),
            ("validate", {"object_name": "housing_v1"}),
            (
                "render_view",
                {
                    "direction": "iso",
                    "objects": "housing_v1",
                    "format": "png",
                    "quality": "high",
                    "azimuth": -40,
                    "elevation": 55,
                    "save_to": str(RENDER_PATH.resolve()),
                },
            ),
            (
                "execute",
                {
                    "code": (
                        "holes = find_holes()\n"
                        "bosses = find_bosses()\n"
                        "print('holes', holes)\n"
                        "print('bosses', bosses)\n"
                    )
                },
            ),
        ]
        report["tools"] = {}
        for name, arguments in calls:
            response = client.request("tools/call", {"name": name, "arguments": arguments}, timeout=180)
            text = _tool_text(response)
            report["tools"][name] = {
                "ok": "error" not in response
                and not (isinstance(response.get("result"), dict) and response["result"].get("isError"))
                and not text.lstrip().startswith("Error:"),
                "text": text[:8000],
            }
    finally:
        report["stderr_tail"] = client.close()[-4000:]
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    summary_path = report_path.parent / "mcp_summary.json"
    _write_summary(report, summary_path)
    portfolio = REPO_ROOT / "portfolio"
    portfolio.mkdir(parents=True, exist_ok=True)
    shutil.copy2(summary_path, portfolio / "mcp_summary.json")
    if RENDER_PATH.exists():
        shutil.copy2(RENDER_PATH, portfolio / "mcp_housing_v1_iso.png")
    return report


def _write_summary(report: dict, path: Path) -> None:
    """Keep the numeric MCP evidence without the server's long instruction text."""
    tools = report.get("tools", {})

    def parsed(name: str):
        text = tools.get(name, {}).get("text", "")
        start = text.find("{")
        end = text.rfind("}")
        if start == -1 or end == -1 or end <= start:
            return None
        try:
            return json.loads(text[start : end + 1])
        except json.JSONDecodeError:
            return None

    measure = parsed("measure") or {}
    imported = parsed("import_cad_file") or {}
    health = parsed("health_check") or {}
    validate_text = tools.get("validate", {}).get("text", "")
    summary = {
        "server": report.get("initialize", {}).get("serverInfo"),
        "protocol_version": report.get("initialize", {}).get("protocolVersion"),
        "health_check_ok": bool(health.get("ok")),
        "import_volume_mm3": imported.get("volume"),
        "import_bbox_mm": imported.get("bbox"),
        "measure_volume_mm3": measure.get("volume"),
        "measure_bbox_mm": measure.get("bbox"),
        "center_of_mass_mm": measure.get("center_of_mass"),
        "face_inventory": measure.get("face_inventory"),
        "validate_passes": "PASS" in validate_text and "\"passes_gate\": true" in validate_text,
        "render_ok": bool(tools.get("render_view", {}).get("ok")),
        "execute_ok": bool(tools.get("execute", {}).get("ok")),
        "execute_text": tools.get("execute", {}).get("text", "")[:2000],
    }
    path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    report = exercise()
    failed = [name for name, item in report.get("tools", {}).items() if not item["ok"]]
    print(f"Wrote {REPORT_PATH.relative_to(REPO_ROOT)}")
    if failed:
        print("Tool calls that returned an error: " + ", ".join(failed))
        raise SystemExit(1)
    print("MCP health_check, import, measure, validate, render_view, and execute completed")


if __name__ == "__main__":
    main()
