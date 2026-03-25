"""
agents/analytics_agent.py — Specialist agent for database analytics.

Responsibilities:
  - Convert natural language questions to SQL and execute against Neon
  - Answer questions about occupancy, revenue, booking stats
  - Self-corrects SQL on failure (up to 3 attempts)
  - Returns structured data alongside a natural language summary

This agent is invoked by the Orchestrator for data/statistics questions.
"""

import json
import logging
import re

from langchain_anthropic import ChatAnthropic
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langchain_core.tools import StructuredTool
from langchain.agents import AgentExecutor, create_tool_calling_agent
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from services.text_to_sql import generate_sql
from config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()

_FORBIDDEN = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|TRUNCATE|ALTER|CREATE|GRANT|REVOKE)\b",
    re.IGNORECASE,
)

# ─── Input Schema ─────────────────────────────────────────────────────────────

class AnalyticsQueryInput(BaseModel):
    question: str = Field(..., description="Natural language question to answer from the database.")

# ─── Prompt ───────────────────────────────────────────────────────────────────

ANALYTICS_SYSTEM = """You are the Analytics Specialist for Blue Horizon Luxury Hotel.
You answer data questions by querying the hotel database.

Guidelines:
- Use query_database for any question requiring live statistics or counts.
- Present numbers clearly: use currency formatting for prices, plain numbers for counts.
- If a query fails, explain what happened in simple terms.
- Never expose SQL syntax or database terminology to guests.
- Frame answers conversationally: "We currently have 3 confirmed bookings this week."
"""

# ─── Agent Factory ────────────────────────────────────────────────────────────

def build_analytics_agent(db: AsyncSession) -> AgentExecutor:
    """Build and return an analytics specialist AgentExecutor."""

    llm = ChatAnthropic(
        model="claude-sonnet-4-20250514",
        api_key=settings.anthropic_api_key,
        max_tokens=600,
        temperature=0.0,
    )

    async def _query_database(question: str) -> str:
        last_error = None
        for attempt in range(1, 4):
            try:
                prompt = (
                    question if attempt == 1
                    else f"{question}\n\nPrevious attempt failed: {last_error}\nPlease fix."
                )
                sql = await generate_sql(prompt)
                if not sql:
                    return json.dumps({"error": "Could not generate a safe query."})
                if _FORBIDDEN.search(sql):
                    return json.dumps({"error": "Only SELECT queries are allowed."})

                result = await db.execute(text(sql))
                rows = [dict(r) for r in result.mappings().all()]
                logger.info(f"AnalyticsAgent attempt {attempt} ok: {sql[:80]}")
                return json.dumps({
                    "success": True,
                    "rows": rows[:50],
                    "row_count": len(rows),
                }, default=str)
            except Exception as e:
                last_error = str(e)
                logger.warning(f"AnalyticsAgent attempt {attempt} failed: {e}")

        return json.dumps({"error": f"Query failed after 3 attempts: {last_error}"})

    tools = [
        StructuredTool.from_function(
            coroutine=_query_database,
            name="query_database",
            description=(
                "Query the hotel database to answer statistics questions: "
                "booking counts, occupancy rates, revenue, room pricing summaries, etc."
            ),
            args_schema=AnalyticsQueryInput,
        ),
    ]

    prompt = ChatPromptTemplate.from_messages([
        ("system", ANALYTICS_SYSTEM),
        MessagesPlaceholder(variable_name="chat_history"),
        ("human", "{input}"),
        MessagesPlaceholder(variable_name="agent_scratchpad"),
    ])

    agent = create_tool_calling_agent(llm=llm, tools=tools, prompt=prompt)
    return AgentExecutor(
        agent=agent, tools=tools,
        max_iterations=4, handle_parsing_errors=True, verbose=False,
    )
