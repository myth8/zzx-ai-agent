"""Optional planning stage for MultiStepAgent.

The design follows smolagents' *planning_interval* idea:
an initial plan is generated before the first action, and the plan can be
refreshed every N action steps. Unlike smolagents' free-text plan, this
project asks for a small JSON object so the plan can be counted and rendered
consistently. Parsing is best-effort: a malformed plan simply disables the
planning step for that turn and never blocks the Agent loop.
"""
from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass
from typing import Any

from .prompts import load_text_prompt, render_template
from .types import ChatMessage, MessageRole, TaskPlan, TokenUsage


logger = logging.getLogger(__name__)

_CODE_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.IGNORECASE | re.DOTALL)
_NUMBERED_LINE_RE = re.compile(r"^\s*(?:\d+[.)、]|[-*])\s+(.+?)\s*$")


@dataclass
class PlanResult:
    plan: TaskPlan | None
    model_message: ChatMessage | None
    duration_ms: int
    error_type: str | None = None
    parse_fallback: bool = False


def _strip_json_fence(text: str) -> str:
    match = _CODE_FENCE_RE.search(text)
    return match.group(1).strip() if match else text.strip()


def _json_candidates(text: str):
    stripped = _strip_json_fence(text)
    yield stripped
    start = stripped.find("{")
    end = stripped.rfind("}")
    if start >= 0 and end > start:
        yield stripped[start:end + 1]


def _fallback_steps(text: str, max_steps: int) -> list[str]:
    steps = []
    for line in _strip_json_fence(text).splitlines():
        match = _NUMBERED_LINE_RE.match(line)
        if match:
            value = match.group(1).strip().strip("`")
            if value:
                steps.append(value)
    # If the model returned plain lines without bullets, keep short lines as a
    # last resort rather than throwing away a usable plan.
    if not steps:
        for line in _strip_json_fence(text).splitlines():
            value = line.strip()
            if value and len(value) <= 300 and not value.lower().startswith(("goal", "success")):
                steps.append(value)
    return steps[:max_steps]


def parse_task_plan(raw: str, task: str, max_steps: int = 6) -> TaskPlan:
    """Parse a planner response; never raises for malformed model output."""
    text = (raw or "").strip()
    for candidate in _json_candidates(text):
        try:
            data = json.loads(candidate)
        except (TypeError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        raw_steps = data.get("steps")
        if isinstance(raw_steps, str):
            raw_steps = [raw_steps]
        if not isinstance(raw_steps, list):
            continue
        steps = [
            str(item).strip()
            for item in raw_steps
            if isinstance(item, (str, int, float)) and str(item).strip()
        ][:max_steps]
        if not steps:
            continue
        return TaskPlan(
            goal=str(data.get("goal") or task[:160]).strip(),
            steps=steps,
            success_criteria=str(data.get("success_criteria") or "").strip(),
            raw=text,
        )

    steps = _fallback_steps(text, max_steps)
    if steps:
        logger.info("planner JSON parse failed; using line fallback steps=%s", len(steps))
        return TaskPlan(
            goal=task[:160],
            steps=steps,
            raw=text,
            parse_fallback=True,
        )

    return TaskPlan(goal=task[:160], steps=[], raw=text, parse_fallback=True)


class TaskPlanner:
    def __init__(
        self,
        model: Any,
        max_steps: int = 6,
        prompt_template: str | None = None,
    ):
        self.model = model
        self.max_steps = max(1, int(max_steps))
        self.prompt_template = prompt_template or load_text_prompt("planner.md")

    def generate(
        self,
        task: str,
        *,
        tool_lines: str,
        history_messages: list[ChatMessage] | None = None,
        is_initial: bool = True,
        remaining_steps: int | None = None,
    ) -> PlanResult:
        started = time.time()
        prompt = render_template(
            self.prompt_template,
            {
                "task": task,
                "tool_lines": tool_lines,
                "max_steps": self.max_steps,
                "is_initial": is_initial,
                "remaining_steps": remaining_steps if remaining_steps is not None else "",
            },
        )
        messages = list(history_messages or [])
        messages.append(ChatMessage(role=MessageRole.USER, content=prompt))
        try:
            response = self.model.generate(messages)
        except Exception as exc:  # noqa: BLE001 - planning is best-effort
            logger.warning("planner model call failed: %s", exc, exc_info=True)
            return PlanResult(
                plan=None,
                model_message=None,
                duration_ms=int((time.time() - started) * 1000),
                error_type=type(exc).__name__,
            )

        plan = parse_task_plan(response.content or "", task, self.max_steps)
        if not plan.steps:
            logger.info("planner produced no usable steps; skipping plan")
            return PlanResult(
                plan=None,
                model_message=response,
                duration_ms=int((time.time() - started) * 1000),
                error_type="PlanParseError",
                parse_fallback=plan.parse_fallback,
            )
        return PlanResult(
            plan=plan,
            model_message=response,
            duration_ms=int((time.time() - started) * 1000),
            parse_fallback=plan.parse_fallback,
        )
