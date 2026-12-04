"""Single-level Managed Agents exposed as ordinary tools.

This is deliberately the MVP version:
- a managed agent is a normal ToolSpec from the parent's point of view;
- child agents get their own fresh memory and tool list;
- child agents do not receive managed-agent tools, so recursion is impossible;
- only the child's final answer is returned to the parent;
- child steps/tokens/duration are aggregated for META and Telemetry.

It follows smolagents' managed-agent idea (name + description + task input)
without managed-agent serialization, nested teams or remote executors.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable

from app.config import Config
from app.llm.tool_registry import build_agent_tools

from .agents import CodeAgent, MultiStepAgent, ToolCallingAgent
from .tools import ToolSpec, build_tool_specs
from .utils import truncate_content


@dataclass
class ManagedAgentStats:
    calls: int = 0
    errors: int = 0
    steps: int = 0
    llm_calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    duration_ms: int = 0
    by_agent: dict[str, dict[str, Any]] = field(default_factory=dict)

    def reset(self) -> None:
        self.calls = 0
        self.errors = 0
        self.steps = 0
        self.llm_calls = 0
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.duration_ms = 0
        self.by_agent = {}

    def to_dict(self) -> dict[str, Any]:
        return {
            "calls": self.calls,
            "errors": self.errors,
            "steps": self.steps,
            "llm_calls": self.llm_calls,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.prompt_tokens + self.completion_tokens,
            "duration_ms": self.duration_ms,
            "by_agent": self.by_agent,
        }


@dataclass
class ManagedAgentTool(ToolSpec):
    """A ToolSpec whose implementation runs a fresh child Agent."""

    agent_factory: Callable[[], MultiStepAgent] | None = None
    stats: ManagedAgentStats = field(default_factory=ManagedAgentStats)
    trace: Any | None = None

    def reset_stats(self) -> None:
        self.stats.reset()

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        if args and len(args) == 1:
            return self.invoke({"task": args[0]})
        return self.invoke(kwargs)

    def invoke(self, arguments: Any) -> Any:
        args = self._coerce_arguments(arguments)
        task = str(args.get("task") or "").strip()
        if not task:
            raise ValueError(f"子 Agent {self.name} 缺少 task 参数")
        if len(task) > 4000:
            task = task[:4000] + "\n[任务已截断]"

        started = time.time()
        self.stats.calls += 1
        if self.trace is not None:
            self.trace.event(
                "managed_agent_start",
                managed_agent=self.name,
                task_chars=len(task),
            )
        child = None
        try:
            if self.agent_factory is None:
                raise RuntimeError(f"子 Agent {self.name} 没有 agent_factory")
            child = self.agent_factory()
            # Child agents never receive managed-agent tools, so this remains
            # a single-level delegation.
            result = child.run(task)
            output = result.output
            text = str(output) if output is not None else ""
            text = truncate_content(text, max_length=Config.MANAGED_AGENT_MAX_OUTPUT_CHARS)
            duration_ms = int((time.time() - started) * 1000)
            usage = child.token_usage
            self.stats.steps += child.step_count
            self.stats.llm_calls += child.llm_calls
            self.stats.prompt_tokens += usage.input_tokens
            self.stats.completion_tokens += usage.output_tokens
            self.stats.duration_ms += duration_ms
            self.stats.by_agent[self.name] = {
                "calls": self.stats.by_agent.get(self.name, {}).get("calls", 0) + 1,
                "steps": child.step_count,
                "llm_calls": child.llm_calls,
                "prompt_tokens": usage.input_tokens,
                "completion_tokens": usage.output_tokens,
                "duration_ms": duration_ms,
            }
            if self.trace is not None:
                self.trace.event(
                    "managed_agent_end",
                    managed_agent=self.name,
                    steps=child.step_count,
                    llm_calls=child.llm_calls,
                    prompt_tokens=usage.input_tokens,
                    completion_tokens=usage.output_tokens,
                    duration_ms=duration_ms,
                    output_chars=len(text),
                )
            return text
        except Exception as exc:  # noqa: BLE001 - parent should receive a tool error
            self.stats.errors += 1
            duration_ms = int((time.time() - started) * 1000)
            self.stats.duration_ms += duration_ms
            if self.trace is not None:
                self.trace.event(
                    "managed_agent_error",
                    managed_agent=self.name,
                    error_type=type(exc).__name__,
                    duration_ms=duration_ms,
                )
            raise RuntimeError(f"子 Agent {self.name} 执行失败：{type(exc).__name__}: {exc}") from exc


def _toolset(specs: dict[str, ToolSpec], names: list[str]) -> list[ToolSpec]:
    missing = [name for name in names if name not in specs]
    if missing:
        raise RuntimeError(f"ManagedAgent 工具缺失：{missing}")
    return [specs[name] for name in names]


def build_managed_agent_tools() -> list[ManagedAgentTool]:
    """Build the single-level managed-agent catalogue for the parent Agent."""
    specs = build_tool_specs(build_agent_tools())
    max_steps = max(1, Config.MANAGED_AGENT_MAX_STEPS)
    common = "请始终使用简体中文。完成后必须给出可直接交付给父 Agent 的最终答案。"

    research_tools = _toolset(specs, ["rag_search"])
    research_instructions = (
        "你是 research_agent，负责 RAG 调研。"
        "先检索知识库，提炼和比较资料，输出带结论的调研报告；"
        "如果资料不足，明确说明缺口，不要编造。\n\n" + common
    )

    code_tools = _toolset(specs, ["calc"])
    code_instructions = (
        "你是 code_analyst，负责代码计算和数据分析。"
        "使用 Python 动作完成计算，展示关键中间结果，最后给出明确数值和结论。"
        "不要只给代码，不要编造计算结果。\n\n" + common
    )

    love_tools = _toolset(specs, ["rag_search", "list_skills", "read_skill"])
    love_instructions = (
        "你是 love_advisor，负责情感与亲密关系咨询。"
        "涉及关系、沟通、安全感等问题时优先检索知识库；"
        "需要具体表达模板时使用 Skills；保持共情但不做医学诊断，"
        "高风险情况建议寻求专业帮助。\n\n" + common
    )

    def factory(engine: str, tools: list[ToolSpec], instructions: str):
        def build() -> MultiStepAgent:
            if engine == "code":
                return CodeAgent(
                    tools=tools,
                    instructions=instructions,
                    max_steps=max_steps,
                    planning_interval=0,
                )
            return ToolCallingAgent(
                tools=tools,
                instructions=instructions,
                max_steps=max_steps,
                planning_interval=0,
            )
        return build

    return [
        ManagedAgentTool(
            name="research_agent",
            description=(
                "【子 Agent】负责 RAG 调研。适合需要检索知识库、整理多段资料、"
                "输出调研结论的任务。输入必须是具体、可独立执行的调研任务。"
            ),
            inputs={
                "task": {
                    "type": "string",
                    "description": "完整、具体的调研任务，包含目标、范围和输出要求。",
                }
            },
            required=["task"],
            output_type="string",
            agent_factory=factory("toolcalling", research_tools, research_instructions),
        ),
        ManagedAgentTool(
            name="code_analyst",
            description=(
                "【子 Agent】负责代码计算和数据分析。适合循环、聚合、预算、"
                "多方案计算等需要多步 Python 动作的任务。输入必须是可独立计算的任务。"
            ),
            inputs={
                "task": {
                    "type": "string",
                    "description": "完整、具体的计算/分析任务，包含输入数据和输出要求。",
                }
            },
            required=["task"],
            output_type="string",
            agent_factory=factory("code", code_tools, code_instructions),
        ),
        ManagedAgentTool(
            name="love_advisor",
            description=(
                "【子 Agent】负责情感与亲密关系咨询。适合异地恋、沟通、安全感、"
                "表白、关系修复等需要知识库和共情表达的任务。"
            ),
            inputs={
                "task": {
                    "type": "string",
                    "description": "完整、具体的情感咨询问题，包含背景和希望获得的帮助。",
                }
            },
            required=["task"],
            output_type="string",
            agent_factory=factory("toolcalling", love_tools, love_instructions),
        ),
    ]
