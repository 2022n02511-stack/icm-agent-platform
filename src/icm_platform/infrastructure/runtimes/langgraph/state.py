"""State definition for the initial LangGraph agent workflow."""

from typing import TypedDict


class AgentState(TypedDict):
    """Data passed through the LangGraph agent workflow."""

    instructions: str
    context: str
    input: dict[str, object]
    response: str
