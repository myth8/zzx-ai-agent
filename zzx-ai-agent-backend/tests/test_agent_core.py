"""Unit tests for the hand-written MultiStepAgent engine.

These tests use fake models so they are deterministic and never call DeepSeek.
"""
import json
import unittest
from unittest import mock

from app.agent_core import CodeAgent, ToolCallingAgent
from app.agent_core.local_python_executor import InterpreterError, LocalPythonExecutor
from app.agent_core.memory import ActionStep, AgentMemory, TaskStep
from app.agent_core.observability import AgentTrace
from app.agent_core.registry import (
    chat_type_for_engine,
    engine_for_chat_type,
    normalize_engine,
)
from app.agent_core.tools import ToolSpec, build_tool_specs
from app.agent_core import runner
from app.agent_core.types import (
    ActionOutput,
    AgentEvent,
    ChatMessage,
    MessageRole,
    Timing,
    TokenUsage,
    ToolCall,
)
from app.llm.tool_registry import build_agent_tools


class ScriptedModel:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = 0

    def generate(self, messages, stop_sequences=None, tools=None):
        self.calls += 1
        if not self.responses:
            raise AssertionError("ScriptedModel ran out of responses")
        response = self.responses.pop(0)
        return ChatMessage(
            role=MessageRole.ASSISTANT,
            content=response.get("content"),
            tool_calls=response.get("tool_calls", []),
            token_usage=TokenUsage(input_tokens=10, output_tokens=5),
        )


def make_tools():
    return list(build_tool_specs(build_agent_tools()).values())


class ToolSpecTest(unittest.TestCase):
    def test_specs_cover_the_same_catalogue_as_langchain(self):
        langchain_names = {tool.name for tool in build_agent_tools()}
        spec_names = {spec.name for spec in make_tools()}
        self.assertEqual(langchain_names, spec_names)

    def test_calc_spec_invokes_langchain_tool(self):
        specs = {spec.name: spec for spec in make_tools()}
        self.assertEqual(specs["calc"].invoke({"expr": "6 * 7"}), "42")

    def test_openai_schema_exposes_required_arguments(self):
        specs = {spec.name: spec for spec in make_tools()}
        schema = specs["calc"].to_openai_schema()["function"]
        self.assertEqual(schema["name"], "calc")
        self.assertIn("expr", schema["parameters"]["properties"])
        self.assertEqual(schema["parameters"]["required"], ["expr"])


class CodeAgentTest(unittest.TestCase):
    def test_python_action_can_compute_and_answer(self):
        model = ScriptedModel([
            {"content": 'Thought: calculate\n```python\nresult = calc(expr="2 + 3")\nprint(result)\n```'},
            {"content": 'Thought: finish\n```python\nfinal_answer(result * 2)\n```'},
        ])
        agent = CodeAgent(tools=make_tools(), model=model, max_steps=3)
        events = []
        final = None
        for item in agent.run_stream("compute"):
            if isinstance(item, AgentEvent):
                events.append(item)
            elif item.is_final_answer:
                final = item.output

        self.assertEqual(final, "55")
        self.assertEqual(agent.step_count, 2)
        self.assertEqual(agent.token_usage.input_tokens, 20)
        self.assertEqual(agent.token_usage.output_tokens, 10)
        self.assertTrue(any(event.kind == "code" for event in events))
        self.assertTrue(any(event.kind == "observe" for event in events))
        self.assertTrue(any(event.kind == "final" for event in events))

    def test_tool_calls_are_counted_from_real_invocations(self):
        model = ScriptedModel([
            {"content": '```python\nprint(calc(expr="6*7"))\n```'},
            {"content": '```python\nfinal_answer("42")\n```'},
        ])
        agent = CodeAgent(tools=make_tools(), model=model, max_steps=3)
        for _ in agent.run_stream("count"):
            pass
        # calc() is the only real tool call; print/final_answer are not tools.
        self.assertEqual(agent.tool_call_count, 1)
        self.assertEqual(agent.tool_error_count, 0)
        self.assertEqual(agent.llm_calls, 2)

    def test_code_without_tools_reports_zero_tool_calls(self):
        model = ScriptedModel([
            {"content": "```python\nfinal_answer(1 + 1)\n```"},
        ])
        agent = CodeAgent(tools=make_tools(), model=model, max_steps=2)
        for _ in agent.run_stream("pure math"):
            pass
        self.assertEqual(agent.tool_call_count, 0)

    def test_execution_error_is_fed_back_then_recovers(self):
        model = ScriptedModel([
            {"content": "```python\nunknown_tool(query='x')\n```"},
            {"content": "```python\nfinal_answer('recovered')\n```"},
        ])
        agent = CodeAgent(tools=make_tools(), model=model, max_steps=3)
        final = None
        for item in agent.run_stream("recover"):
            if not isinstance(item, AgentEvent) and item.is_final_answer:
                final = item.output
        self.assertEqual(final, "recovered")
        self.assertIsNotNone(agent.memory.steps[1].error)

    def test_dangerous_import_is_rejected(self):
        executor = LocalPythonExecutor([], timeout_seconds=5)
        with self.assertRaises(InterpreterError):
            executor("import os\nos.system('echo unsafe')")


class ToolCallingAgentTest(unittest.TestCase):
    def test_native_tool_call_then_final_answer(self):
        model = ScriptedModel([
            {"content": None, "tool_calls": [ToolCall("calc", {"expr": "2 + 3"}, "c1")]},
            {"content": None, "tool_calls": [ToolCall("final_answer", {"answer": "5"}, "c2")]},
        ])
        agent = ToolCallingAgent(tools=make_tools(), model=model, max_steps=3)
        events = []
        final = None
        for item in agent.run_stream("compute"):
            if isinstance(item, AgentEvent):
                events.append(item)
            elif item.is_final_answer:
                final = item.output

        self.assertEqual(final, "5")
        self.assertEqual(agent.tool_call_count, 1)
        self.assertEqual(agent.step_count, 2)
        self.assertTrue(any("calc" in event.text for event in events))

    def test_direct_text_answer_is_accepted(self):
        model = ScriptedModel([{"content": "I think the answer is 5."}])
        agent = ToolCallingAgent(tools=make_tools(), model=model, max_steps=3)
        final = None
        for item in agent.run_stream("compute"):
            if not isinstance(item, AgentEvent) and item.is_final_answer:
                final = item.output
        self.assertEqual(final, "I think the answer is 5.")
        self.assertEqual(agent.llm_calls, 1)
        self.assertIsNone(agent.memory.steps[-1].error)

    def test_empty_model_output_gets_retry_observation(self):
        model = ScriptedModel([
            {"content": ""},
            {"content": None, "tool_calls": [ToolCall("final_answer", {"answer": "5"}, "c1")]},
        ])
        agent = ToolCallingAgent(tools=make_tools(), model=model, max_steps=3)
        final = None
        for item in agent.run_stream("compute"):
            if not isinstance(item, AgentEvent) and item.is_final_answer:
                final = item.output
        self.assertEqual(final, "5")
        self.assertIsNotNone(agent.memory.steps[1].error)

    def test_unknown_tool_is_returned_as_observation(self):
        model = ScriptedModel([
            {"content": None, "tool_calls": [ToolCall("missing_tool", {}, "c1")]},
            {"content": None, "tool_calls": [ToolCall("final_answer", {"answer": "ok"}, "c2")]},
        ])
        agent = ToolCallingAgent(tools=make_tools(), model=model, max_steps=3)
        final = None
        for item in agent.run_stream("test"):
            if not isinstance(item, AgentEvent) and item.is_final_answer:
                final = item.output
        self.assertEqual(final, "ok")
        responses = agent.memory.steps[1].tool_responses
        self.assertIn("未知工具", responses[0].content)


class ContextManagementTest(unittest.TestCase):
    def test_old_action_steps_are_omitted_and_messages_are_truncated(self):
        memory = AgentMemory("system prompt")
        memory.append(TaskStep(task="task"))
        for index in range(6):
            step = ActionStep(step_number=index + 1, timing=Timing(start_time=0, end_time=1))
            step.model_output_message = ChatMessage(
                role=MessageRole.ASSISTANT,
                content=f"assistant-{index} " + ("x" * 800),
            )
            step.observations = "observation-" + ("y" * 800)
            memory.append(step)

        messages = memory.to_messages(
            max_chars=3000,
            keep_recent_steps=2,
            max_message_chars=300,
        )
        stats = memory.last_context_stats
        self.assertGreaterEqual(stats["omitted_steps"], 4)
        self.assertLessEqual(stats["kept_steps"], 2)
        self.assertGreater(stats["truncated_messages"], 0)
        self.assertLessEqual(sum(len(m.content or "") for m in messages), 3000)
        self.assertTrue(any("上下文压缩" in (m.content or "") for m in messages))

    def test_no_compaction_without_budget(self):
        memory = AgentMemory("system")
        memory.append(TaskStep(task="task"))
        messages = memory.to_messages()
        self.assertEqual(len(messages), 2)


class ObservabilityTest(unittest.TestCase):
    def test_trace_sink_receives_the_same_redacted_payload(self):
        received = []
        trace = AgentTrace("react", session_id="s", request_id="r", run_id="run-1", sink=received.append)
        trace.run_start(task_chars=10)
        trace.run_finish(status="success", steps=1)
        self.assertEqual([item["event"] for item in received], ["run_start", "run_finish"])
        self.assertEqual(received[0]["run_id"], "run-1")
        self.assertNotIn("message", received[0])

    def test_telemetry_recorder_is_inert_without_flask_context(self):
        from app.telemetry import TelemetryRecorder

        recorder = TelemetryRecorder("code", "session", "request", user_id=1)
        self.assertFalse(recorder.start())
        self.assertFalse(recorder.enabled)

    def test_structured_trace_events_are_json_and_content_free(self):
        with self.assertLogs("agent.trace", level="INFO") as captured:
            trace = AgentTrace("code", session_id="session-1", request_id="request-1")
            trace.run_start(task_chars=42, tools=6)
            trace.step_end(step=1, duration_ms=12, tool_calls=2, context={"chars": 100})
            trace.run_finish(status="success", steps=1)

        payloads = []
        for line in captured.output:
            if "agent_trace " in line:
                payloads.append(json.loads(line.split("agent_trace ", 1)[1]))
        self.assertEqual([p["event"] for p in payloads], ["run_start", "step_end", "run_finish"])
        self.assertEqual(payloads[0]["engine"], "code")
        self.assertEqual(payloads[0]["session_id"], "session-1")
        self.assertEqual(payloads[1]["duration_ms"], 12)
        self.assertNotIn("task", payloads[0])


class AgentMetricsCallbackTest(unittest.TestCase):
    def test_extracts_tokens_from_llm_output(self):
        from types import SimpleNamespace
        from app.llm.agent_metrics import AgentMetricsCallback

        metrics = AgentMetricsCallback()
        response = SimpleNamespace(
            llm_output={"token_usage": {"prompt_tokens": 12, "completion_tokens": 3}},
            generations=[],
        )
        metrics.on_llm_end(response)
        self.assertEqual(metrics.llm_calls, 1)
        self.assertEqual(metrics.prompt_tokens, 12)
        self.assertEqual(metrics.completion_tokens, 3)

    def test_nested_tool_calls_are_not_double_counted(self):
        from app.llm.agent_metrics import AgentMetricsCallback

        metrics = AgentMetricsCallback()
        metrics.on_tool_start({}, "outer", run_id="outer-id", parent_run_id="agent-id")
        metrics.on_tool_start({}, "inner", run_id="inner-id", parent_run_id="outer-id")
        self.assertEqual(metrics.tool_calls, 1)
        metrics.on_tool_end("ok", run_id="inner-id", parent_run_id="outer-id")
        metrics.on_tool_end("ok", run_id="outer-id", parent_run_id="agent-id")
        self.assertEqual(metrics.tool_calls, 1)


class RunnerTest(unittest.TestCase):
    def test_stream_maps_events_and_meta(self):
        class FakeAgent:
            step_count = 2
            llm_calls = 3
            planning_interval = 3
            planning_calls = 1
            planning_prompt_tokens = 8
            planning_completion_tokens = 4
            planning_duration_ms = 50
            plan_steps = 3
            planning_errors = 0
            tool_call_count = 1
            tool_error_count = 0
            token_usage = TokenUsage(input_tokens=30, output_tokens=12)

            def managed_agent_stats(self):
                return {
                    "calls": 1,
                    "errors": 0,
                    "steps": 3,
                    "llm_calls": 3,
                    "prompt_tokens": 20,
                    "completion_tokens": 5,
                    "duration_ms": 50,
                    "by_agent": {"research_agent": {"calls": 1}},
                }

            def run_stream(self, task):
                yield AgentEvent("think", "working")
                yield AgentEvent("code", "print(1)")
                yield AgentEvent("final", "done")
                yield ActionOutput(output="done", is_final_answer=True)

        with mock.patch.object(runner, "_build_agent", return_value=FakeAgent()):
            chunks = list(runner.stream_multistep_agent("code", "task", "system"))
        self.assertIn("[THINK] working", chunks)
        self.assertIn("[CODE] print(1)", chunks)
        self.assertIn("[FINAL] done", chunks)
        meta = json.loads(next(chunk for chunk in chunks if chunk.startswith("[META]")).split(" ", 1)[1])
        self.assertEqual(meta["engine"], "code")
        self.assertEqual(meta["steps"], 2)
        self.assertEqual(meta["llm_calls"], 3)
        self.assertEqual(meta["planning_calls"], 1)
        self.assertEqual(meta["plan_steps"], 3)
        self.assertEqual(meta["managed_agent_calls"], 1)
        self.assertEqual(meta["managed_agent_steps"], 3)
        self.assertEqual(meta["total_llm_calls"], 6)
        self.assertEqual(meta["tool_calls"], 1)


class PlanningParameterTest(unittest.TestCase):
    def test_planning_interval_query_is_validated(self):
        from flask import Flask
        from app.routes.manus import _resolve_planning_interval

        app = Flask(__name__)
        with app.test_request_context('/?planning_interval=3'):
            self.assertEqual(_resolve_planning_interval(), 3)
        with app.test_request_context('/?planning_interval=0'):
            self.assertEqual(_resolve_planning_interval(), 0)
        with app.test_request_context('/?planning_interval=-1'):
            with self.assertRaises(ValueError):
                _resolve_planning_interval()


class EngineResolutionTest(unittest.TestCase):
    def test_session_engine_cannot_be_switched(self):
        from app.routes.manus import _resolve_engine
        session = {"chat_type": "agent"}
        self.assertEqual(_resolve_engine("", session), "react")
        self.assertEqual(_resolve_engine("langchain", session), "react")
        with self.assertRaises(ValueError):
            _resolve_engine("code", session)


class EngineRegistryTest(unittest.TestCase):
    def test_aliases_and_chat_types(self):
        self.assertEqual(normalize_engine("langchain"), "react")
        self.assertEqual(chat_type_for_engine("react"), "agent")
        self.assertEqual(chat_type_for_engine("toolcalling"), "toolcalling")
        self.assertEqual(engine_for_chat_type("code"), "code")
        with self.assertRaises(ValueError):
            normalize_engine("not-an-engine")


if __name__ == "__main__":
    unittest.main()


class PlannerTest(unittest.TestCase):
    def test_json_plan_is_parsed_and_clamped(self):
        from app.agent_core.planner import parse_task_plan

        raw = json.dumps({
            "goal": "写一份计划",
            "steps": ["检索资料", "整理观点", "输出结论", "多余步骤"],
            "success_criteria": "有引用",
        })
        plan = parse_task_plan(raw, "task", max_steps=3)
        self.assertEqual(plan.goal, "写一份计划")
        self.assertEqual(plan.steps, ["检索资料", "整理观点", "输出结论"])
        self.assertFalse(plan.parse_fallback)

    def test_fenced_json_plan_is_parsed(self):
        from app.agent_core.planner import parse_task_plan

        raw = '```json\n{"goal":"g","steps":["a","b"]}\n```'
        plan = parse_task_plan(raw, "task", max_steps=6)
        self.assertEqual(plan.steps, ["a", "b"])

    def test_numbered_plan_falls_back_without_json(self):
        from app.agent_core.planner import parse_task_plan

        plan = parse_task_plan("1. 查询知识库\n2. 整理答案", "task", max_steps=6)
        self.assertEqual(plan.steps, ["查询知识库", "整理答案"])
        self.assertTrue(plan.parse_fallback)

    def test_invalid_plan_returns_empty_steps(self):
        from app.agent_core.planner import parse_task_plan

        plan = parse_task_plan("", "task", max_steps=6)
        self.assertEqual(plan.steps, [])
        self.assertTrue(plan.parse_fallback)


class PlanningAgentTest(unittest.TestCase):
    def test_planning_adds_one_call_and_is_injected_into_memory(self):
        from app.agent_core.memory import PlanningStep

        plan = json.dumps({
            "goal": "回答问题",
            "steps": ["检索知识", "给出结论"],
            "success_criteria": "回答完整",
        })
        model = ScriptedModel([
            {"content": plan},
            {"content": None, "tool_calls": [ToolCall("final_answer", {"answer": "ok"}, "c1")]},
        ])
        agent = ToolCallingAgent(
            tools=make_tools(),
            model=model,
            max_steps=2,
            planning_interval=1,
        )
        events = []
        final = None
        for item in agent.run_stream("question"):
            if isinstance(item, AgentEvent):
                events.append(item)
            elif item.is_final_answer:
                final = item.output

        self.assertEqual(final, "ok")
        self.assertEqual(agent.step_count, 1)
        self.assertEqual(agent.llm_calls, 2)
        self.assertEqual(agent.planning_calls, 1)
        self.assertEqual(agent.plan_steps, 2)
        self.assertTrue(any(isinstance(step, PlanningStep) for step in agent.memory.steps))
        self.assertTrue(any("执行计划" in event.text for event in events))
        messages = agent.memory.to_messages()
        self.assertTrue(any("## 执行计划" in (message.content or "") for message in messages))

    def test_planning_disabled_does_not_add_a_call(self):
        model = ScriptedModel([
            {"content": "直接回答"},
        ])
        agent = ToolCallingAgent(tools=make_tools(), model=model, max_steps=2)
        for _ in agent.run_stream("question"):
            pass
        self.assertEqual(agent.planning_calls, 0)
        self.assertEqual(agent.llm_calls, 1)

    def test_bad_plan_degrades_without_blocking_task(self):
        model = ScriptedModel([
            {"content": ""},
            {"content": None, "tool_calls": [ToolCall("final_answer", {"answer": "ok"}, "c1")]},
        ])
        agent = ToolCallingAgent(
            tools=make_tools(),
            model=model,
            max_steps=2,
            planning_interval=1,
        )
        final = None
        for item in agent.run_stream("question"):
            if not isinstance(item, AgentEvent) and item.is_final_answer:
                final = item.output
        self.assertEqual(final, "ok")
        self.assertEqual(agent.planning_errors, 1)
        self.assertEqual(agent.step_count, 1)

    def test_interval_replans_after_two_action_steps(self):
        plan = json.dumps({"goal": "计算", "steps": ["调用计算工具", "给出结果"]})
        model = ScriptedModel([
            {"content": plan},
            {"content": None, "tool_calls": [ToolCall("calc", {"expr": "1+1"}, "c1")]},
            {"content": None, "tool_calls": [ToolCall("calc", {"expr": "2+2"}, "c2")]},
            {"content": plan},
            {"content": None, "tool_calls": [ToolCall("final_answer", {"answer": "4"}, "c3")]},
        ])
        agent = ToolCallingAgent(
            tools=make_tools(),
            model=model,
            max_steps=4,
            planning_interval=2,
        )
        for _ in agent.run_stream("question"):
            pass
        self.assertEqual(agent.planning_calls, 2)
        self.assertEqual(agent.llm_calls, 5)
        planning_steps = [step for step in agent.memory.steps if hasattr(step, "is_initial")]
        self.assertEqual(len(planning_steps), 2)
        self.assertTrue(planning_steps[0].is_initial)
        self.assertFalse(planning_steps[1].is_initial)

    def test_replan_keeps_chronological_order(self):
        from app.agent_core.memory import PlanningStep, ActionStep
        from app.agent_core.types import TaskPlan

        memory = AgentMemory("system")
        memory.append(TaskStep(task="task"))
        first = ActionStep(step_number=1)
        first.model_output_message = ChatMessage(role=MessageRole.ASSISTANT, content="first action")
        memory.append(first)
        memory.append(PlanningStep(
            step_number=2,
            plan=TaskPlan(goal="updated", steps=["next"]),
            is_initial=False,
        ))
        second = ActionStep(step_number=2)
        second.model_output_message = ChatMessage(role=MessageRole.ASSISTANT, content="second action")
        memory.append(second)
        contents = [message.content or "" for message in memory.to_messages()]
        first_index = contents.index("first action")
        plan_index = next(i for i, value in enumerate(contents) if "## 执行计划" in value)
        second_index = contents.index("second action")
        self.assertLess(first_index, plan_index)
        self.assertLess(plan_index, second_index)

    def test_planning_can_be_omitted_from_planner_history(self):
        memory = AgentMemory("system")
        memory.append(TaskStep(task="task"))
        from app.agent_core.memory import PlanningStep
        from app.agent_core.types import TaskPlan

        memory.append(PlanningStep(
            step_number=1,
            plan=TaskPlan(goal="g", steps=["a"]),
        ))
        with_plan = memory.to_messages()
        without_plan = memory.to_messages(include_planning=False, include_system=False)
        self.assertTrue(any("执行计划" in (message.content or "") for message in with_plan))
        self.assertFalse(any("执行计划" in (message.content or "") for message in without_plan))


class ManagedAgentTest(unittest.TestCase):
    class FakeChild:
        step_count = 2
        llm_calls = 2
        token_usage = TokenUsage(input_tokens=12, output_tokens=3)

        def run(self, task):
            from app.agent_core.types import RunResult
            return RunResult(
                output="child answer",
                state="success",
                steps=[],
                token_usage=self.token_usage,
                duration_seconds=0.2,
                tool_calls=1,
            )

    def make_tool(self, child=None):
        from app.agent_core.managed_agents import ManagedAgentTool

        return ManagedAgentTool(
            name="research_agent",
            description="research",
            inputs={"task": {"type": "string", "description": "task"}},
            required=["task"],
            agent_factory=lambda: child or self.FakeChild(),
        )

    def test_child_output_and_stats_are_returned(self):
        tool = self.make_tool()
        self.assertEqual(tool.invoke({"task": "research this"}), "child answer")
        self.assertEqual(tool.stats.calls, 1)
        self.assertEqual(tool.stats.steps, 2)
        self.assertEqual(tool.stats.prompt_tokens, 12)
        self.assertEqual(tool.stats.completion_tokens, 3)
        self.assertEqual(tool.stats.by_agent["research_agent"]["calls"], 1)

    def test_missing_task_is_rejected(self):
        with self.assertRaises(ValueError):
            self.make_tool().invoke({})

    def test_child_failure_is_counted_and_raised(self):
        class BrokenChild:
            step_count = 1
            llm_calls = 1
            token_usage = TokenUsage()

            def run(self, task):
                raise RuntimeError("boom")

        tool = self.make_tool(BrokenChild())
        with self.assertRaises(RuntimeError):
            tool.invoke({"task": "fail"})
        self.assertEqual(tool.stats.errors, 1)
        self.assertEqual(tool.stats.calls, 1)

    def test_catalog_has_three_managed_agents_and_no_recursion(self):
        from app.agent_core.managed_agents import build_managed_agent_tools

        tools = {tool.name: tool for tool in build_managed_agent_tools()}
        self.assertEqual(
            set(tools),
            {"research_agent", "code_analyst", "love_advisor"},
        )
        for tool in tools.values():
            self.assertIn("task", tool.inputs)
            child = tool.agent_factory()
            child_tool_names = set(child.tools)
            self.assertNotIn("research_agent", child_tool_names)
            self.assertNotIn("code_analyst", child_tool_names)
            self.assertNotIn("love_advisor", child_tool_names)


class ToolTraceTest(unittest.TestCase):
    def test_code_agent_trace_includes_real_tool_names(self):
        events = []
        trace = AgentTrace("code", session_id="s", request_id="r", sink=events.append)
        model = ScriptedModel([
            {"content": '```python\nprint(calc(expr="6*7"))\n```'},
            {"content": '```python\nfinal_answer("42")\n```'},
        ])
        agent = CodeAgent(tools=make_tools(), model=model, max_steps=3)
        agent.trace = trace
        for _ in agent.run_stream("count"):
            pass
        tool_events = [e for e in events if e["event"].startswith("tool_")]
        self.assertEqual([e["event"] for e in tool_events], ["tool_start", "tool_end"])
        self.assertEqual(tool_events[0]["tool"], "calc")
        self.assertEqual(tool_events[1]["tool"], "calc")

    def test_tool_calling_trace_includes_real_tool_names(self):
        events = []
        trace = AgentTrace("toolcalling", session_id="s", request_id="r", sink=events.append)
        model = ScriptedModel([
            {"content": None, "tool_calls": [ToolCall("calc", {"expr": "6*7"}, "c1")]},
            {"content": None, "tool_calls": [ToolCall("final_answer", {"answer": "42"}, "c2")]},
        ])
        agent = ToolCallingAgent(tools=make_tools(), model=model, max_steps=3)
        agent.trace = trace
        for _ in agent.run_stream("count"):
            pass
        tool_events = [e for e in events if e["event"].startswith("tool_")]
        self.assertEqual([e["event"] for e in tool_events], ["tool_start", "tool_end"])
        self.assertEqual(tool_events[0]["tool"], "calc")


class ParallelToolTest(unittest.TestCase):
    def test_only_allowlisted_tools_are_parallel_safe(self):
        specs = {spec.name: spec for spec in make_tools()}
        for name in ("get_time", "calc", "list_skills", "read_skill"):
            self.assertTrue(specs[name].parallel_safe, name)
        for name in ("rag_search", "get_now_weather"):
            self.assertFalse(specs[name].parallel_safe, name)

        from app.agent_core.managed_agents import build_managed_agent_tools
        for tool in build_managed_agent_tools():
            self.assertFalse(tool.parallel_safe, tool.name)

    def test_parallel_batch_preserves_order_and_tracks_metrics(self):
        import threading

        state = {"active": 0, "max_active": 0}
        lock = threading.Lock()

        def make_spec(name):
            def run(value):
                with lock:
                    state["active"] += 1
                    state["max_active"] = max(state["max_active"], state["active"])
                try:
                    import time
                    time.sleep(0.08)
                    return f"{name}:{value}"
                finally:
                    with lock:
                        state["active"] -= 1
            return ToolSpec(
                name=name,
                description=name,
                inputs={"value": {"type": "string", "description": "value"}},
                required=["value"],
                func=run,
                parallel_safe=True,
            )

        tools = [make_spec("safe_a"), make_spec("safe_b")]
        model = ScriptedModel([
            {"content": None, "tool_calls": [
                ToolCall("safe_a", {"value": "a"}, "c1"),
                ToolCall("safe_b", {"value": "b"}, "c2"),
            ]},
            {"content": None, "tool_calls": [ToolCall("final_answer", {"answer": "done"}, "c3")]},
        ])
        agent = ToolCallingAgent(
            tools=tools,
            model=model,
            max_steps=2,
            parallel_tool_calls=True,
            max_tool_workers=2,
        )
        events = []
        for item in agent.run_stream("parallel"):
            if isinstance(item, AgentEvent):
                events.append(item)
        self.assertGreaterEqual(state["max_active"], 2)
        self.assertEqual(agent.parallel_batches, 1)
        self.assertEqual(agent.tool_call_count, 2)
        step = next(s for s in agent.memory.steps if isinstance(s, ActionStep))
        self.assertEqual([r.content for r in step.tool_responses], ["safe_a:a", "safe_b:b"])
        self.assertTrue(any("并行调用工具 safe_a" in e.text for e in events))

    def test_unsafe_batch_stays_sequential(self):
        def make_spec(name, safe):
            return ToolSpec(
                name=name,
                description=name,
                inputs={"value": {"type": "string", "description": "value"}},
                required=["value"],
                func=lambda value: f"{name}:{value}",
                parallel_safe=safe,
            )

        tools = [make_spec("safe_a", True), make_spec("unsafe_b", False)]
        model = ScriptedModel([
            {"content": None, "tool_calls": [
                ToolCall("safe_a", {"value": "a"}, "c1"),
                ToolCall("unsafe_b", {"value": "b"}, "c2"),
            ]},
            {"content": None, "tool_calls": [ToolCall("final_answer", {"answer": "done"}, "c3")]},
        ])
        agent = ToolCallingAgent(
            tools=tools,
            model=model,
            max_steps=2,
            parallel_tool_calls=True,
        )
        for _ in agent.run_stream("serial"):
            pass
        self.assertEqual(agent.parallel_batches, 0)
        self.assertEqual(agent.tool_call_count, 2)

    def test_parallel_flag_off_makes_no_parallel_batch(self):
        model = ScriptedModel([
            {"content": None, "tool_calls": [
                ToolCall("calc", {"expr": "1+1"}, "c1"),
                ToolCall("get_time", {}, "c2"),
            ]},
            {"content": None, "tool_calls": [ToolCall("final_answer", {"answer": "done"}, "c3")]},
        ])
        agent = ToolCallingAgent(tools=make_tools(), model=model, max_steps=2, parallel_tool_calls=False)
        for _ in agent.run_stream("serial"):
            pass
        self.assertEqual(agent.parallel_batches, 0)
