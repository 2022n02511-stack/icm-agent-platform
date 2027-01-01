"""Factory boundary and default workflow construction for LangGraph."""

import asyncio
import json
from collections.abc import AsyncIterator, Mapping
from typing import Protocol, cast

from langchain_core.messages import HumanMessage, SystemMessage

from icm_platform.application.runtime_adapter import RuntimeInvocation
from icm_platform.domain.primitives import thaw_json
from icm_platform.infrastructure.runtimes.langgraph.context_loader import (
    LangGraphContextLoader,
)
from icm_platform.infrastructure.runtimes.langgraph.model import (
    LangGraphModel,
    LangGraphModelResolver,
)
from icm_platform.infrastructure.runtimes.langgraph.state import AgentState
from langgraph.graph import END, START, StateGraph


class LangGraphRunnable(Protocol):
    """Minimal interface required from a compiled LangGraph workflow."""

    def astream(
        self,
        input: Mapping[str, object],
        *,
        stream_mode: str,
        version: str,
    ) -> AsyncIterator[Mapping[str, object]]: ...

    async def aclose(self) -> None:
        """Release resources owned by the workflow."""
        ...


class LangGraphFactory(Protocol):
    """Construct a compiled LangGraph workflow for an invocation.

    Implementations must either return a fully initialized runnable that
    owns its resources or release partially acquired resources before raising.
    """

    def build(self, invocation: RuntimeInvocation) -> LangGraphRunnable: ...


class DefaultLangGraphFactory:
    """Build a task-execution workflow using a resolved model."""

    def __init__(
        self,
        model_resolver: LangGraphModelResolver,
        context_loader: LangGraphContextLoader | None = None,
    ) -> None:
        self._model_resolver = model_resolver
        self._context_loader = context_loader or LangGraphContextLoader()

    def build(self, invocation: RuntimeInvocation) -> LangGraphRunnable:
        """Construct and compile a workflow for the supplied invocation."""
        context = self._context_loader.load(invocation.workspace)

        instructions = invocation.resolved_context.task_revision.instructions

        async def run_agent(state: AgentState) -> dict[str, str]:
            """Execute the task using the resolved model."""
            system_prompt = "\n\n".join(
                section
                for section in (state["instructions"], state["context"])
                if section
            )
            user_prompt = json.dumps(
                state["input"],
                ensure_ascii=False,
                sort_keys=True,
            )

            response = await model.generate(
                messages=[
                    SystemMessage(content=system_prompt),
                    HumanMessage(content=user_prompt),
                ],
            )

            content = response.content
            if not isinstance(content, str):
                content = json.dumps(content, ensure_ascii=False)

            return {"response": content}

        graph = StateGraph(AgentState)
        graph.add_node("agent", run_agent)
        graph.add_edge(START, "agent")
        graph.add_edge("agent", END)

        compiled = graph.compile()

        initial_state: AgentState = {
            "instructions": instructions,
            "context": context,
            "input": cast(dict[str, object], thaw_json(invocation.input)),
            "response": "",
        }

        model = self._model_resolver.resolve(
            invocation.resolved_context.model_config,
        )

        return _CompiledLangGraphRunnable(compiled, initial_state, model)


class _CompiledLangGraphRunnable:
    """Adapt a compiled graph and manage its model lifecycle."""

    def __init__(
        self,
        graph: object,
        initial_state: AgentState,
        model: LangGraphModel,
    ) -> None:
        self._graph = graph
        self._initial_state = initial_state
        self._model = model
        self._closed = False
        self._close_lock = asyncio.Lock()

    async def aclose(self) -> None:
        """Close the model once, allowing retries if cleanup fails."""
        async with self._close_lock:
            if self._closed:
                return

            await self._model.aclose()
            self._closed = True

    async def _stream(
        self,
        input: Mapping[str, object],
        *,
        stream_mode: str,
        version: str,
    ) -> AsyncIterator[Mapping[str, object]]:
        graph = self._graph

        if not hasattr(graph, "astream"):
            raise TypeError("Compiled LangGraph workflow has no astream method.")

        state = {**self._initial_state, **input}

        async for chunk in graph.astream(
            state,
            stream_mode=stream_mode,
            version=version,
        ):
            yield chunk

    def astream(
        self,
        input: Mapping[str, object],
        *,
        stream_mode: str,
        version: str,
    ) -> AsyncIterator[Mapping[str, object]]:
        return self._stream(
            input,
            stream_mode=stream_mode,
            version=version,
        )
