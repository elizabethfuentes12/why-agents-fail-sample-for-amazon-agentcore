# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
"""Episode 2 — Send only the tools that matter.

The agent owns all 40 tools. SemanticToolHook (BeforeInvocationEvent) trims them to the
top-3 by vector similarity before each request. Same questions, without and with the hook.

The notebook writes SemanticToolHook in its § 2.3 cell; this script imports the same class
from semantic_tools.py.

Run:  .venv/bin/python ep2_send_only_relevant_tools.py
"""
import os

from dotenv import load_dotenv
from strands import Agent
from strands.models.openai import OpenAIModel

from semantic_tools import ALL_TOOLS, SemanticToolHook, tools_used

load_dotenv()

MODEL = OpenAIModel(
    client_args={"api_key": os.environ["OPENAI_API_KEY"]},
    model_id="gpt-4.1-mini",
    params={"temperature": 0},
)
PROMPT = "You are a travel assistant. Keep answers to one sentence."
QUESTIONS = [
    "How much is a room at the Cliffside Resort?",
    "Does the Cliffside Resort have a spa?",
    "What's the weather forecast for Tokyo next week?",
    "Is flight AA100 delayed?",
    "How many euros is 200 US dollars?",
    "Do I need a visa to visit Japan with a Chilean passport?",
]

hook = SemanticToolHook(ALL_TOOLS, top_k=3)

# 1. One agent with all 40 tools + the hook, two turns of the same conversation
print("One agent, two turns")
agent = Agent(model=MODEL, tools=ALL_TOOLS, hooks=[hook], system_prompt=PROMPT,
              callback_handler=None)
for q in ["How much is a room at the Cliffside Resort?", "Book it for John Smith for 2 nights."]:
    result = agent(q)
    print(f"\n  you  : {q}")
    print(f"  hook : {hook.last_selected}")
    print(f"  agent: {result}")
    print(f"  conversation so far: {len(agent.messages)} messages")

# 2. Same six questions, one conversation per agent: all 40 tools vs the hook
print("\n\nSix questions: 40 tools vs top-3")
agents = {
    "40 tools": Agent(model=MODEL, tools=ALL_TOOLS, system_prompt=PROMPT, callback_handler=None),
    "top-3": Agent(model=MODEL, tools=ALL_TOOLS, hooks=[hook], system_prompt=PROMPT, callback_handler=None),
}
totals = {label: 0 for label in agents}

for q in QUESTIONS:
    print(f"\n{q}")
    for label, agent in agents.items():
        start = len(agent.messages)
        result = agent(q)
        tokens = result.metrics.latest_agent_invocation.usage["inputTokens"]
        totals[label] += tokens
        print(f"  {label:8}: used {tools_used(agent, start)}  {tokens:,} input tokens "
              f"· {len(agent.messages)} messages")
    print(f"  hook offered: {hook.last_selected}")

print(f"\n40 tools: {totals['40 tools']:,} input tokens")
print(f"top-3   : {totals['top-3']:,} input tokens "
      f"({1 - totals['top-3'] / totals['40 tools']:.0%} fewer)")
print(f"embedding tokens (index once + every question): {hook.embed_tokens:,}")
