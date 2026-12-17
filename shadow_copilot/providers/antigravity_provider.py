"""Native Google Antigravity ConversationService provider (optional, auto-archived warm turns)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from .base import LLMMessage, LLMProvider, LLMResponse, ProviderError


class AntigravityClient:
    """Thin HTTP+JSON client for Antigravity's local Connect ConversationService."""

    def __init__(
        self,
        ls_address: str | None = None,
        csrf_token: str | None = None,
        app_data_dir: Path | None = None,
        project_id: str | None = None,
    ) -> None:
        self.ls_address = (
            ls_address if ls_address is not None else os.environ.get("ANTIGRAVITY_LS_ADDRESS", "")
        ).strip()
        self.csrf_token = (
            csrf_token if csrf_token is not None else os.environ.get("ANTIGRAVITY_CSRF_TOKEN", "")
        ).strip()
        env_app_dir = os.environ.get("ANTIGRAVITY_APP_DATA_DIR", "").strip()
        self.app_data_dir = app_data_dir or (
            Path(env_app_dir) if env_app_dir else Path.home() / ".gemini" / "antigravity"
        )
        raw_proj = (project_id if project_id is not None else os.environ.get("ANTIGRAVITY_PROJECT_ID", "")).strip()
        self.project_id = raw_proj if raw_proj and raw_proj != "outside-of-project" else ""

    @property
    def is_available(self) -> bool:
        return bool(self.ls_address and self.csrf_token)

    def agentapi_bin(self) -> str:
        env_bin = os.environ.get("AGENTAPI_BIN", "").strip()
        if env_bin and Path(env_bin).exists():
            return env_bin
        found = shutil.which("agentapi")
        if found:
            return found
        candidate = self.app_data_dir / "bin" / "agentapi"
        return str(candidate) if candidate.exists() else ""

    def rpc(self, method: str, payload: dict[str, Any], timeout: int = 20) -> dict[str, Any]:
        if not self.is_available:
            raise ProviderError("ANTIGRAVITY_LS_ADDRESS or ANTIGRAVITY_CSRF_TOKEN is not set.")
        url = f"http://{self.ls_address}/product.v1.ConversationService/{method}"
        req = urllib.request.Request(
            url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Connect-Protocol-Version": "1",
                "x-antigravity-csrf-token": self.csrf_token,
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")[:300]
            raise ProviderError(f"Antigravity RPC {method} HTTP {exc.code}: {err_body}") from exc
        except Exception as exc:
            raise ProviderError(f"Antigravity RPC {method} failed: {exc}") from exc

    def create_conversation(
        self,
        *,
        title: str,
        model: str,
        prompt_text: str,
        tags: list[str] | None = None,
        archived: bool = False,
    ) -> str:
        body: dict[str, Any] = {
            "title": title,
            "model": model,
            "tags": tags or ["shadow-copilot"],
            "prompt": [{"text": prompt_text}],
        }
        if self.project_id:
            body["projectId"] = self.project_id
        res = self.rpc("CreateConversation", body)
        conv = res.get("conversation", res)
        cid = str(conv.get("id", "")).strip()
        if not cid:
            raise ProviderError(f"CreateConversation did not return an id: {res}")
        if archived:
            self.archive_conversation(cid)
        return cid

    def get_conversation(self, conversation_id: str) -> dict[str, Any]:
        res = self.rpc("GetConversation", {"conversationId": conversation_id})
        return res.get("conversation", res)

    def archive_conversation(self, conversation_id: str) -> None:
        try:
            self.rpc(
                "UpdateConversation",
                {"conversationId": conversation_id, "annotations": {"archived": True}},
            )
        except Exception:
            pass

    def delete_conversation(self, conversation_id: str) -> None:
        try:
            self.rpc("DeleteConversation", {"conversationId": conversation_id})
        except Exception:
            pass

    def current_max_step(self, conversation_id: str) -> int:
        path = self.app_data_dir / "brain" / conversation_id / ".system_generated" / "logs" / "transcript.jsonl"
        if not path.exists():
            return -1
        max_step = -1
        for raw_line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                idx = int(json.loads(raw_line).get("step_index", -1))
                if idx > max_step:
                    max_step = idx
            except Exception:
                continue
        return max_step

    def read_latest_response(self, conversation_id: str, after_step: int = 0) -> tuple[int, str, str]:
        logs_dir = self.app_data_dir / "brain" / conversation_id / ".system_generated" / "logs"
        for fname in ("transcript_full.jsonl", "transcript.jsonl"):
            path = logs_dir / fname
            if not path.exists():
                continue
            max_step = after_step
            text = ""
            model = ""
            for raw_line in path.read_text(encoding="utf-8", errors="replace").splitlines():
                raw_line = raw_line.strip()
                if not raw_line:
                    continue
                try:
                    entry = json.loads(raw_line)
                except json.JSONDecodeError:
                    continue
                idx = int(entry.get("step_index", -1))
                if idx > after_step and entry.get("type") == "PLANNER_RESPONSE" and entry.get("status") == "DONE":
                    content = str(entry.get("content", "")).strip()
                    if content:
                        max_step = max(max_step, idx)
                        text = content
                        model = str(entry.get("model", ""))
            if text:
                return max_step, text, model
        return after_step, "", ""


class AntigravityProvider(LLMProvider):
    """LLMProvider backed by Antigravity's native local agent runtime.

    Internal HUD / reflection conversations are immediately marked `archived: true`
    so they never clutter the user's main conversation sidebar.
    """

    def __init__(self, cfg: dict[str, Any], *, reuse_session: bool = False):
        self.provider_name = "antigravity"
        self.model = str(cfg.get("model", "gemini-3.5-flash-lite") or "gemini-3.5-flash-lite").strip()
        self.default_timeout = int(cfg.get("timeout_seconds", 30) or 30)
        self.reuse_session = reuse_session
        self.client = AntigravityClient()
        self._warm_cid = ""
        self._warm_turns = 0
        self._warm_system_hash = ""

    def is_configured(self) -> bool:
        return bool(self.model and self.client.is_available)

    def launch_visible_agent_task(
        self,
        *,
        title: str,
        prompt: str,
        tags: list[str] | None = None,
    ) -> tuple[str, str]:
        """Launch a visible Antigravity Agent conversation (used by 'Let AI Do It').

        Returns (conversation_id, model_used) or raises ProviderError if the model
        immediately drops into an empty/429 turn.
        """
        cid = self.client.create_conversation(
            title=title,
            model=self.model,
            prompt_text=prompt,
            tags=tags or ["shadow-copilot-delegate", self.model],
            archived=False,
        )
        time.sleep(5.0)
        try:
            conv = self.client.get_conversation(cid)
            rs = str(conv.get("state", {}).get("runState", ""))
        except Exception:
            rs = "RUN_STATE_RUNNING"
        _, resp_text, _ = self.client.read_latest_response(cid, 0)
        if rs == "RUN_STATE_RUNNING" or bool(resp_text):
            return cid, self.model
        self.client.delete_conversation(cid)
        raise ProviderError(f"Antigravity model '{self.model}' returned an empty or rate-limited turn.")

    def complete(
        self,
        messages: list[LLMMessage],
        *,
        json_mode: bool = False,
        temperature: float | None = None,
        max_tokens: int | None = None,
        timeout_seconds: int | None = None,
    ) -> LLMResponse:
        if not self.is_configured():
            raise ProviderError("Antigravity environment variables not present.")

        system_text = "\n\n".join(m.content for m in messages if m.role == "system").strip()
        user_text = "\n\n".join(m.content for m in messages if m.role != "system").strip()
        timeout = int(timeout_seconds if timeout_seconds is not None else self.default_timeout)
        t0 = time.time()

        use_warm = self.reuse_session and bool(self.client.agentapi_bin())
        if use_warm and self._warm_cid and (self._warm_turns >= 24 or self._warm_system_hash != str(hash(system_text))):
            self.client.delete_conversation(self._warm_cid)
            self._warm_cid = ""
            self._warm_turns = 0

        ephemeral = not use_warm
        if use_warm and self._warm_cid:
            cid = self._warm_cid
            after_step = self.client.current_max_step(cid)
            proc = subprocess.run(
                [self.client.agentapi_bin(), "send-message", cid, user_text],
                capture_output=True,
                text=True,
                timeout=10,
            )
            if proc.returncode != 0:
                self.client.delete_conversation(cid)
                self._warm_cid = ""
                self._warm_turns = 0
                return self.complete(
                    messages,
                    json_mode=json_mode,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    timeout_seconds=timeout_seconds,
                )
            self._warm_turns += 1
        else:
            full_prompt = f"{system_text}\n\n---\n{user_text}" if system_text else user_text
            cid = self.client.create_conversation(
                title="Shadow Copilot (Background)",
                model=self.model,
                prompt_text=full_prompt,
                tags=["shadow-copilot-bg", self.model],
                archived=True,
            )
            after_step = 0
            if use_warm:
                self._warm_cid = cid
                self._warm_turns = 1
                self._warm_system_hash = str(hash(system_text))

        deadline = t0 + timeout
        poll = 0.12 if timeout <= 30 else 1.5
        saw_running = False
        final_text = ""
        used_model = self.model
        while time.time() < deadline:
            time.sleep(poll)
            _, text, rec_model = self.client.read_latest_response(cid, after_step)
            if text:
                final_text = text
                used_model = rec_model or self.model
                break
            if time.time() - t0 >= 3.5:
                try:
                    conv = self.client.get_conversation(cid)
                    rs = str(conv.get("state", {}).get("runState", ""))
                    if rs == "RUN_STATE_RUNNING":
                        saw_running = True
                    elif rs == "RUN_STATE_IDLE" and (saw_running or time.time() - t0 >= 5.0):
                        _, text2, rec_model2 = self.client.read_latest_response(cid, after_step)
                        if text2:
                            final_text = text2
                            used_model = rec_model2 or self.model
                        break
                except Exception:
                    pass

        if ephemeral:
            self.client.delete_conversation(cid)

        if not final_text:
            if use_warm and cid == self._warm_cid:
                self.client.delete_conversation(cid)
                self._warm_cid = ""
                self._warm_turns = 0
            raise ProviderError(f"Antigravity model '{self.model}' returned no text within {timeout}s.")

        return LLMResponse(
            text=final_text,
            model=used_model,
            provider=self.provider_name,
            latency_ms=int((time.time() - t0) * 1000),
        )

    def close(self) -> None:
        if self._warm_cid:
            self.client.delete_conversation(self._warm_cid)
            self._warm_cid = ""
            self._warm_turns = 0
