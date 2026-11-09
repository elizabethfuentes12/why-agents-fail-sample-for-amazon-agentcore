# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
"""Part 1 — Two models, one agent (same code as the notebook).

1.2 Two models · 1.3 What each one costs · 1.4 The same four requests on each model · 1.5 A router asks a strategy

Run:  AWS_PROFILE=<profile> .venv/bin/python ep1_two_models_one_agent.py
"""
import time
from typing import Any

from strands import Agent
from strands.models import BedrockModel, ModelRouter, RoutingCandidate, RoutingContext, RoutingStrategy

# 1.2 Two models: a small one for routine lookups, a more capable one for hard work
ROUTINE = BedrockModel(model_id="us.amazon.nova-lite-v1:0", region_name="us-east-1")
ADVANCED = BedrockModel(model_id="global.anthropic.claude-haiku-4-5-20251001-v1:0", region_name="us-east-1")

# 1.3 What each one costs: USD per 1M tokens (input, output), AWS Price List API, Amazon Bedrock, us-east-1, 30-Oct-2026
PRICE = {"routine": (0.06, 0.24), "advanced": (1.00, 5.00)}
print(f"advanced costs {PRICE['advanced'][0] / PRICE['routine'][0]:.1f}x per input token "
      f"and {PRICE['advanced'][1] / PRICE['routine'][1]:.1f}x per output token")

# 1.4 The same four requests on each model: one agent per model, created once; only the question changes
PROMPT = "You are a helpful assistant. Keep answers to three sentences or fewer."
QUESTIONS = [
    "What time zone is Tokyo in?",
    "Design a rollback-safe idempotency-key migration for a payments service.",
    "What is the capital of Australia?",
    "Compare optimistic and pessimistic locking and recommend one for a high-write inventory table.",
]
agents = {
    "routine": Agent(model=ROUTINE, system_prompt=PROMPT, callback_handler=None),
    "advanced": Agent(model=ADVANCED, system_prompt=PROMPT, callback_handler=None),
}
totals = {name: 0.0 for name in agents}

for q in QUESTIONS:
    print(f"\n{q}")
    for name, agent in agents.items():
        start = time.perf_counter()
        result = agent(q)
        seconds = time.perf_counter() - start
        usage = result.metrics.latest_agent_invocation.usage
        cost = (usage["inputTokens"] * PRICE[name][0] + usage["outputTokens"] * PRICE[name][1]) / 1_000_000
        totals[name] += cost
        print(f"  {name:9}: {seconds:4.1f} s  {usage['inputTokens']:3} in / {usage['outputTokens']:3} out  ${cost:.6f}")
        print(f"             {str(result).strip()[:70]!r}")

print()
for name, cost in totals.items():
    print(f"always {name:9}: ${cost:.6f}")


# 1.5 A router asks a strategy which model to use
def latest_user_text(messages):
    for m in reversed(messages):
        if m.get("role") == "user":
            return "".join(b.get("text", "") for b in m.get("content", []) if "text" in b)
    return ""


class ShowWhatIAmAsked(RoutingStrategy):
    async def select(self, context: RoutingContext, **kwargs: Any) -> RoutingCandidate | None:
        print(f"asked: which of {[c.name for c in context.candidates]} for \"{latest_user_text(context.messages)}\"")
        for c in context.candidates:
            print(f"  {c.name:9}: {c.description}")
        return None   # decline: the router serves its default model, the first candidate (advanced, the one I trust)


router = ModelRouter(
    models=[
        RoutingCandidate(ADVANCED, name="advanced", description="Multi-step reasoning, systems design, trade-off analysis."),
        RoutingCandidate(ROUTINE, name="routine", description="Short factual questions and routine lookups."),
    ],
    strategy=ShowWhatIAmAsked(),
)
agent = Agent(model=router, system_prompt=PROMPT, callback_handler=None)
print()
agent(QUESTIONS[1])
