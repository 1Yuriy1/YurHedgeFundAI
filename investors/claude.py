"""Lets ai-hedge-fund's agents use the Claude login on this Mac instead of an API key. No tools, text in and text out."""
import json
import subprocess
import tempfile

MODEL = "claude-sonnet-5-6"


class ClaudeLogin:
    model = MODEL

    def complete(self, system, user):
        with tempfile.TemporaryDirectory() as empty:
            done = subprocess.run(
                ["claude", "-p", "--model", MODEL, "--tools", "", "--strict-mcp-config", "--setting-sources", "",
                 "--disable-slash-commands", "--no-session-persistence", "--output-format", "json", "--system-prompt", system],
                input=user, capture_output=True, text=True, timeout=180, cwd=empty)
        if done.returncode:
            raise RuntimeError((done.stderr or done.stdout).strip()[:200])
        answer = json.loads(done.stdout)
        if answer.get("is_error"):
            raise RuntimeError(str(answer.get("result"))[:200])
        return answer["result"]
