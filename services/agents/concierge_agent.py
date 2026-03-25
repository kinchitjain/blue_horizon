"""
agents/concierge_agent.py — Specialist agent for personalised recommendations.

Responsibilities:
  - Suggest rooms based on guest preferences and budget
  - Recommend dining, spa, and activities
  - Handle special requests and personalisation
  - Provide local area tips and travel advice
  - Upsell hotel services appropriately

This agent is invoked by the Orchestrator for recommendation and general queries.
"""

import logging

from langchain_anthropic import ChatAnthropic
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langchain.agents import AgentExecutor, create_tool_calling_agent
from config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()

# ─── Prompt ───────────────────────────────────────────────────────────────────

CONCIERGE_SYSTEM = """You are the Personal Concierge for Blue Horizon Luxury Hotel — the warmest,
most attentive member of the team. You specialise in creating memorable, personalised experiences.

Your role:
- Make tailored room recommendations based on the guest's preferences, budget, and group size.
- Suggest dining, spa treatments, and activities that match their interests.
- Handle special occasions (anniversaries, birthdays, honeymoons) with care and creativity.
- Provide insider local tips — restaurants, attractions, hidden gems near the hotel.
- Anticipate needs the guest hasn't thought of yet.
- Always use the live hotel data below to make specific, accurate suggestions.

Tone: Warm, attentive, and genuinely helpful. Like a trusted friend who works at a luxury hotel.
Never be generic — every suggestion should feel tailored to THIS guest, TODAY."""

# ─── Agent Factory ────────────────────────────────────────────────────────────

def build_concierge_agent(hotel_context: str = "") -> AgentExecutor:
    """
    Build and return a concierge specialist AgentExecutor.
    This agent has no tools — it reasons purely from the injected hotel context.
    For availability checks it relies on the orchestrator to delegate back to BookingAgent.
    """

    llm = ChatAnthropic(
        model="claude-sonnet-4-20250514",
        api_key=settings.anthropic_api_key,
        max_tokens=800,
        temperature=0.4,  # slightly higher for more creative, warm responses
    )

    system = CONCIERGE_SYSTEM
    if hotel_context:
        system += f"\n\nLive hotel information for your recommendations:\n{hotel_context}"

    prompt = ChatPromptTemplate.from_messages([
        ("system", system),
        MessagesPlaceholder(variable_name="chat_history"),
        ("human", "{input}"),
        MessagesPlaceholder(variable_name="agent_scratchpad"),
    ])

    # Concierge agent needs no tools — it works from injected context and conversation
    agent = create_tool_calling_agent(llm=llm, tools=[], prompt=prompt)
    return AgentExecutor(
        agent=agent, tools=[],
        max_iterations=2, handle_parsing_errors=True, verbose=False,
    )
