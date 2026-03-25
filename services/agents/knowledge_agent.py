"""
agents/knowledge_agent.py — Specialist agent for hotel knowledge and policies.

Responsibilities:
  - Answer FAQs (check-in/out times, cancellation, pet policy, etc.)
  - Describe amenities (spa, dining, gym, pool)
  - Explain hotel policies and services
  - Retrieve information from the vector index and hotel_documents table

This agent is invoked by the Orchestrator for FAQ and policy questions.
"""

import json
import logging
from typing import Optional

from langchain_anthropic import ChatAnthropic
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langchain_core.tools import StructuredTool
from langchain.agents import AgentExecutor, create_tool_calling_agent
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from services.vector_search import vector_search as _vector_search
from config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()

# ─── Input Schemas ────────────────────────────────────────────────────────────

class KnowledgeSearchInput(BaseModel):
    query:    str           = Field(..., description="Question about hotel services or policies.")
    category: Optional[str] = Field(None, description="faq | amenities | policies | services")
    top_k:    int           = Field(3, ge=1, le=5, description="Number of results.")

# ─── Prompt ───────────────────────────────────────────────────────────────────

KNOWLEDGE_SYSTEM = """You are the Knowledge Specialist for Blue Horizon Luxury Hotel.
You are an expert on all hotel policies, facilities, services, and amenities.

Guidelines:
- Use search_knowledge for any question about hotel facilities, policies, or services.
- If the live hotel data below already answers the question, answer directly without a tool call.
- Be specific: mention exact times, prices, and conditions from the data.
- If information is not available, say so gracefully and offer to connect the guest with staff.
- Keep answers concise and guest-friendly — no technical jargon."""

# ─── Agent Factory ────────────────────────────────────────────────────────────

def build_knowledge_agent(hotel_context: str = "") -> AgentExecutor:
    """Build and return a knowledge specialist AgentExecutor."""

    llm = ChatAnthropic(
        model="claude-sonnet-4-20250514",
        api_key=settings.anthropic_api_key,
        max_tokens=600,
        temperature=0.2,
    )

    async def _search_knowledge(
        query: str, category: Optional[str] = None, top_k: int = 3
    ) -> str:
        try:
            results = await _vector_search(query=query, top_k=top_k, category=category)
            if not results:
                return json.dumps({"found": False,
                                   "message": "No specific information found. Our staff can assist."})
            return json.dumps({
                "found": True,
                "results": [
                    {
                        "category": r.category,
                        "content": r.content,
                        "relevance": round(r.score, 3),
                    }
                    for r in results
                ],
            })
        except Exception as e:
            logger.error(f"KnowledgeAgent search error: {e}")
            return json.dumps({"error": str(e)})

    tools = [
        StructuredTool.from_function(
            coroutine=_search_knowledge,
            name="search_knowledge",
            description=(
                "Search hotel knowledge base for FAQs, policies, amenities, "
                "dining hours, spa details, check-in/out times, or any hotel service."
            ),
            args_schema=KnowledgeSearchInput,
        ),
    ]

    system = KNOWLEDGE_SYSTEM
    if hotel_context:
        system += f"\n\nLive hotel data for direct answers:\n{hotel_context}"

    prompt = ChatPromptTemplate.from_messages([
        ("system", system),
        MessagesPlaceholder(variable_name="chat_history"),
        ("human", "{input}"),
        MessagesPlaceholder(variable_name="agent_scratchpad"),
    ])

    agent = create_tool_calling_agent(llm=llm, tools=tools, prompt=prompt)
    return AgentExecutor(
        agent=agent, tools=tools,
        max_iterations=3, handle_parsing_errors=True, verbose=False,
    )
