# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
"""Part 2 — A decision model picks the model (same code as the notebook).

2.2 The call, once · 2.3 The routing strategy · 2.4 Demo: six requests, always-advanced vs routed · 2.5 Totals

Run:  AWS_PROFILE=<profile> .venv/bin/python ep2_decision_model_picks_the_model.py   (needs OPENAI_API_KEY in .env)
"""
import asyncio
import os
import time
from typing import Any

from dotenv import load_dotenv
from openai import AsyncOpenAI
from strands import Agent
from strands.models import BedrockModel, ModelRouter, RoutingCandidate, RoutingContext, RoutingStrategy

load_dotenv()
OAI = AsyncOpenAI(api_key=os.environ["OPENAI_API_KEY"])

# Same two models, prices and prompt as Part 1
ROUTINE = BedrockModel(model_id="us.amazon.nova-lite-v1:0", region_name="us-east-1")
ADVANCED = BedrockModel(model_id="global.anthropic.claude-haiku-4-5-20251001-v1:0", region_name="us-east-1")
PRICE = {"routine": (0.06, 0.24), "advanced": (1.00, 5.00)}      # USD per 1M tokens (input, output)
DECISION_PRICE = 0.10                                            # gpt-6-luna on Decisions: USD per 1M input tokens, output not charged
PROMPT = "You are a helpful assistant. Keep answers to three sentences or fewer."
CANDIDATES = [
    RoutingCandidate(ADVANCED, name="advanced", description="Multi-step reasoning, systems design, trade-off analysis."),
    RoutingCandidate(ROUTINE, name="routine", description="Short factual questions and routine lookups."),
]


def latest_user_text(messages):
    for m in reversed(messages):
        if m.get("role") == "user":
            return "".join(b.get("text", "") for b in m.get("content", []) if "text" in b)
    return ""


# 2.3 The routing strategy
class OpenAIDecisionsRoutingStrategy(RoutingStrategy):
    def __init__(self):
        self.decisions = []   # (chosen model, confidence, seconds, input tokens) per request

    async def select(self, context: RoutingContext, **kwargs: Any) -> RoutingCandidate | None:
        if context.attempts:          # route the opening attempt only
            return None
        start = time.perf_counter()
        choices = [{"value": c.name, "description": c.description or c.name} for c in context.candidates]
        resp = await OAI.decisions.create(
            model="gpt-6-luna", input=latest_user_text(context.messages),
            questions=[{"type": "choice", "name": "model", "instructions": "Which model should handle this request?",
                        "choices": choices}],
        )
        answer = next(a for a in resp.answers if getattr(a, "name", None) == "model")
        self.decisions.append((answer.choice, answer.confidence, time.perf_counter() - start, resp.usage.input_tokens))
        return next((c for c in context.candidates if c.name == answer.choice), None)



async def main():
    # 2.2 The call, once
    resp = await OAI.decisions.create(
        model="gpt-6-luna", input="What time zone is Tokyo in?",
        questions=[{"type": "choice", "name": "model", "instructions": "Which model should handle this request?",
                    "choices": [
                        {"value": "routine", "description": "Short factual questions and routine lookups."},
                        {"value": "advanced", "description": "Multi-step reasoning, systems design, trade-off analysis."},
                    ]}],
    )
    answer = resp.answers[0]
    print(f"choice     : {answer.choice}")
    print(f"confidence : {answer.confidence:.2f}")
    for p in answer.probabilities:
        print(f"  {p.value:9}: {p.probability:.2f}")
    print(f"usage      : {resp.usage.input_tokens} input tokens, {resp.usage.output_tokens} output tokens")

    strategy = OpenAIDecisionsRoutingStrategy()
    router = ModelRouter(models=CANDIDATES, strategy=strategy)
    agents = {
        "always advanced": Agent(model=ADVANCED, system_prompt=PROMPT, callback_handler=None),
        "routed": Agent(model=router, system_prompt=PROMPT, callback_handler=None),
    }

    # 2.4 Demo: six requests
    QUESTIONS = [
        "What time zone is Tokyo in?",
        "Design a rollback-safe idempotency-key migration for a payments service.",
        "What is the capital of Australia?",
        "Compare optimistic and pessimistic locking and recommend one for a high-write inventory table.",
        "What is the boiling point of water in Fahrenheit?",
        "Plan a zero-downtime migration of a 2 TB PostgreSQL database to a new region, including rollback.",
    ]
    totals = {"always advanced": [0.0, 0.0], "routed": [0.0, 0.0]}      # [seconds, dollars]
    for q in QUESTIONS:
        print(f"\n{q}")
        for label, agent in agents.items():
            start = time.perf_counter()
            result = await agent.invoke_async(q)
            seconds = time.perf_counter() - start
            usage = result.metrics.latest_agent_invocation.usage
            if label == "routed":
                chosen, confidence, decide_s, decide_tokens = strategy.decisions[-1]
                cost = (usage["inputTokens"] * PRICE[chosen][0] + usage["outputTokens"] * PRICE[chosen][1]
                        + decide_tokens * DECISION_PRICE) / 1_000_000
                where = f"-> {chosen} (confidence {confidence:.2f}, decided in {decide_s * 1000:.0f} ms)"
            else:
                chosen, cost, where = "advanced", (usage["inputTokens"] * PRICE["advanced"][0] + usage["outputTokens"] * PRICE["advanced"][1]) / 1_000_000, ""
            totals[label][0] += seconds
            totals[label][1] += cost
            print(f"  {label:15}: {seconds:4.1f} s  {usage['inputTokens']:3} in / {usage['outputTokens']:3} out  ${cost:.6f}  {where}")

    # 2.5 Totals
    print()
    for label, (seconds, cost) in totals.items():
        print(f"{label:15}: {seconds:5.1f} s  ${cost:.6f}")


asyncio.run(main())
