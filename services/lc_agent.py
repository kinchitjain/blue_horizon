"""
lc_agent.py — Entry point for the multi-agent system.

This module is the bridge between the FastAPI layer and the multi-agent
orchestrator. It preserves the existing run_agent() interface so the
router and fastapi_layer need no changes.

Architecture:
  fastapi_layer → run_agent() → orchestrator → specialist agents
                                    ├── BookingAgent
                                    ├── KnowledgeAgent
                                    ├── AnalyticsAgent
                                    └── ConciergeAgent
"""

import logging
import time
from dataclasses import dataclass, field
from typing import Any, Optional, Union
from uuid import UUID

from langchain_anthropic import ChatAnthropic
from langchain_core.callbacks import AsyncCallbackHandler
from sqlalchemy.ext.asyncio import AsyncSession

from config import get_settings
from services.orchestrator import run_orchestrator

logger = logging.getLogger(__name__)
settings = get_settings()


# ─── Compatibility shims (used by router for response serialisation) ──────────

@dataclass
class AgentStep:
    tool_name:   str
    tool_input:  dict
    tool_result: str
    duration_ms: float
    error:       Optional[str] = None


@dataclass
class AgentResult:
    response:          str
    intent:            str
    steps:             list = field(default_factory=list)
    iterations:        int  = 0
    total_duration_ms: float = 0.0
    agent_used:        str  = "orchestrator"


# ─── Main entry point (called by fastapi_layer) ───────────────────────────────

async def run_agent(
    message:    str,
    history:    list[dict],
    db:         AsyncSession,
    session_id: str,
) -> AgentResult:
    """
    Delegate to the multi-agent orchestrator and return a unified AgentResult.
    The interface is identical to the old single-agent version so the
    FastAPI layer and router need zero changes.
    """
    result = await run_orchestrator(
        message=message,
        history=history,
        db=db,
        session_id=session_id,
    )

    return AgentResult(
        response=result.response,
        intent=result.intent,
        steps=result.steps,
        iterations=result.iterations,
        total_duration_ms=result.total_duration_ms,
        agent_used=result.agent_used,
    )
