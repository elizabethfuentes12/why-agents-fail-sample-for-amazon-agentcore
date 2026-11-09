# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
"""Part 1 — What your AI agent sends on every call (same code as the notebook).

1.2 Connect a model · 1.3 Write a tool · 1.4 Build and run the agent · 1.5 Inspect what the model read
1.7 A hook on BeforeModelCallEvent · 1.8 / 1.10 An agent with the hook: same question, 2 tools vs all 40

Run:  .venv/bin/python ep1_what_the_agent_sends.py
"""
import json
import os

from dotenv import load_dotenv
from strands import Agent, tool
from strands.hooks import BeforeModelCallEvent, HookProvider, HookRegistry
from strands.models.openai import OpenAIModel

from semantic_tools import ALL_TOOLS

# 1.2 Connect a model
load_dotenv()

MODEL = OpenAIModel(
    client_args={"api_key": os.environ["OPENAI_API_KEY"]},
    model_id="gpt-4.1-mini",
    params={"temperature": 0},
)


# 1.3 Write a tool
@tool
def get_hotel_room_rates(hotel: str) -> dict:
    """Get how much rooms cost at a specific hotel — nightly price/rate in USD per room type.

    Use this for questions about price, cost, how much a room is, or room rates.

    Args:
        hotel: Exact hotel name.
    """
    rows = [{"type": "Standard", "rate": 180}, {"type": "Ocean View", "rate": 260}]
    return {"status": "success", "content": [{"json": {"rooms": rows}}]}


@tool
def get_current_weather(city: str) -> dict:
    """Get CURRENT weather conditions (temperature now) for a city.

    Args:
        city: City name.
    """
    return {"status": "success", "content": [{"json": {"city": city, "temperature_c": 21}}]}


# 1.4 Build and run the agent (the default callback handler streams the tool call and the answer)
PROMPT = "You are a travel assistant. Keep answers to one sentence."
QUESTION = "How much is a room at the Cliffside Resort?"

agent = Agent(model=MODEL, tools=[get_hotel_room_rates, get_current_weather], system_prompt=PROMPT)
result = agent(QUESTION)
print()

# 1.5 Inspect what the model read
print(json.dumps(get_hotel_room_rates.tool_spec, indent=2, ensure_ascii=False))


# 1.7 My hook
class ShowWhatIsSent(HookProvider):
    """Before every model call: print what this call carries."""

    def register_hooks(self, registry: HookRegistry) -> None:
        registry.add_callback(BeforeModelCallEvent, self.show)

    def show(self, event: BeforeModelCallEvent) -> None:
        agent = event.agent
        system = "system prompt + " if agent.system_prompt else ""
        print(f"  -> model call: {system}{len(agent.messages)} messages "
              f"+ {len(agent.tool_names)} tool specs")


# 1.8 Demo, 2 tools · 1.10 Demo, 40 tools
for tools in ([get_hotel_room_rates, get_current_weather], ALL_TOOLS):
    agent = Agent(model=MODEL, tools=tools, system_prompt=PROMPT,
                  hooks=[ShowWhatIsSent()], callback_handler=None)
    print(f"\n{len(agent.tool_names)} tools")
    result = agent(QUESTION)
    print(f"  tool used    : {list(result.metrics.tool_metrics)}")
    print(f"  model calls  : {result.metrics.cycle_count}")
    print(f"  input tokens : {result.metrics.latest_agent_invocation.usage['inputTokens']:,}")
    print(f"  answer       : {result}")
