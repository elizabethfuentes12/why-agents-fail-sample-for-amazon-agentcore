# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
"""Episode 3 — Let a decision model pick the tool.

OpenAIToolHook from ../openai_decisions_demo.ipynb: the OpenAI Decisions API (gpt-6-luna)
answers one `choice` question — which tool answers this request? — and the hook swaps
that one tool into the agent. Registered on BeforeInvocationEvent (like SemanticToolHook)
so it runs once per request.

Run:  .venv/bin/python ep3_decision_models.py
"""
import asyncio
import os

from dotenv import load_dotenv
from strands import Agent
from strands.models.openai import OpenAIModel

from semantic_tools import ALL_TOOLS, OpenAIToolHook, SemanticToolHook, tools_used

load_dotenv()

# 3.1 Same setup as Parts 1 and 2
MODEL = OpenAIModel(
    client_args={"api_key": os.environ["OPENAI_API_KEY"]},
    model_id="gpt-4.1-mini",
    params={"temperature": 0},
)
PROMPT = "You are a travel assistant. Keep answers to one sentence."

# 3.2 The selector lives in OpenAIToolHook (semantic_tools.py)
# 3.4 Demo · 3.5 Totals · 3.6 The honest cost
QUESTIONS = [
    "How much is a room at the Cliffside Resort?",
    "Does the Cliffside Resort have a spa?",
    "What's the weather forecast for Tokyo next week?",
    "Is flight AA100 delayed?",
    "How many euros is 200 US dollars?",
    "Do I need a visa to visit Japan with a Chilean passport?",
]

async def main():
    vector_hook = SemanticToolHook(ALL_TOOLS, top_k=3)
    decision_hook = OpenAIToolHook()
    agents = {
        "40 tools": Agent(model=MODEL, tools=ALL_TOOLS, system_prompt=PROMPT, callback_handler=None),
        "vector top-3": Agent(model=MODEL, tools=ALL_TOOLS, hooks=[vector_hook], system_prompt=PROMPT,
                              callback_handler=None),
        "decision": Agent(model=MODEL, tools=ALL_TOOLS, hooks=[decision_hook], system_prompt=PROMPT,
                          callback_handler=None),
    }
    totals = {label: 0 for label in agents}

    for q in QUESTIONS:
        print(f"\n{q}")
        for label, agent in agents.items():
            start = len(agent.messages)
            result = await agent.invoke_async(q)
            tokens = result.metrics.latest_agent_invocation.usage["inputTokens"]
            totals[label] += tokens
            print(f"  {label:12}: {len(agent.tool_names):2} tools sent, used "
                  f"{tools_used(agent, start)}  {tokens:,} input tokens · {len(agent.messages)} messages")
        print(f"  decision model picked {decision_hook.last[0]} (confidence {decision_hook.last[1]:.2f})")

    print()
    for label, tokens in totals.items():
        print(f"{label:12}: {tokens:,} agent input tokens")
    print(f"\nselector cost — vector: {vector_hook.embed_tokens:,} embedding tokens "
          f"(index once + each question) · decision: {decision_hook.selector_tokens:,} "
          f"gpt-6-luna input tokens")


asyncio.run(main())
