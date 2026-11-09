# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
"""Part 3 — Run the decision model on your laptop, and compare it with an LLM classifier (same code as the notebook).

3.1 Strands Decider, asked once · 3.2 The same strategy, a local model · 3.3 Strands' own LLM classifier
3.4 Demo: the same six requests, three ways · 3.5 Summary

Run:  AWS_PROFILE=<profile> .venv/bin/python ep3_strands_decider_and_classifier.py   (needs OPENAI_API_KEY in .env)
"""
import asyncio
import os
import statistics
import time
from typing import Any

from dotenv import load_dotenv
from openai import AsyncOpenAI
from strands import Agent
from strands.models import BedrockModel, ModelRouter, RoutingCandidate, RoutingContext, RoutingStrategy
from strands.models.routing import ClassifierStrategy
from strands_decider.infer import load_engine
from strands_decider.schema import ChoiceQuestion

load_dotenv()
OAI = AsyncOpenAI(api_key=os.environ["OPENAI_API_KEY"])

ROUTINE = BedrockModel(model_id="us.amazon.nova-lite-v1:0", region_name="us-east-1")
ADVANCED = BedrockModel(model_id="global.anthropic.claude-haiku-4-5-20251001-v1:0", region_name="us-east-1")
PROMPT = "You are a helpful assistant. Keep answers to three sentences or fewer."
CANDIDATES = [
    RoutingCandidate(ADVANCED, name="advanced", description="Multi-step reasoning, systems design, trade-off analysis."),
    RoutingCandidate(ROUTINE, name="routine", description="Short factual questions and routine lookups."),
]
INSTRUCTIONS = "Which model should handle this request?"


def latest_user_text(messages):
    for m in reversed(messages):
        if m.get("role") == "user":
            return "".join(b.get("text", "") for b in m.get("content", []) if "text" in b)
    return ""


# 3.1 Strands Decider, asked once: the open-source decision model, running on this machine
engine = load_engine("StrandsAgents/strands-decider-2B-qwen3.5-v1-2610", device="mps")   # "cpu" or "cuda" on other machines
question = ChoiceQuestion(instructions=INSTRUCTIONS, criteria={c.name: c.description for c in CANDIDATES})
resp = engine.ask("What time zone is Tokyo in?", {"model": question})
answer = resp.answers["model"]
print(f"choice     : {answer.choice}")
print(f"confidence : {answer.confidence:.2f}")
for option, probability in answer.probabilities.items():
    print(f"  {option:9}: {probability:.2f}")
print(f"usage      : {resp.usage.input_tokens} input tokens, {resp.usage.output_tokens} output tokens")


# 3.2 The same strategy, a local model: only the body of select changes
class DeciderRoutingStrategy(RoutingStrategy):
    confidence = None

    async def select(self, context: RoutingContext, **kwargs: Any) -> RoutingCandidate | None:
        if context.attempts:
            return None
        question = ChoiceQuestion(instructions=INSTRUCTIONS, criteria={c.name: c.description or c.name for c in context.candidates})
        resp = await asyncio.to_thread(engine.ask, latest_user_text(context.messages), {"model": question})
        answer = resp.answers["model"]
        self.confidence = answer.confidence
        return next((c for c in context.candidates if c.name == answer.choice), None)


class OpenAIDecisionsRoutingStrategy(RoutingStrategy):
    """Part 2's strategy, unchanged."""

    confidence = None

    async def select(self, context: RoutingContext, **kwargs: Any) -> RoutingCandidate | None:
        if context.attempts:
            return None
        choices = [{"value": c.name, "description": c.description or c.name} for c in context.candidates]
        resp = await OAI.decisions.create(
            model="gpt-6-luna", input=latest_user_text(context.messages),
            questions=[{"type": "choice", "name": "model", "instructions": INSTRUCTIONS, "choices": choices}],
        )
        answer = next(a for a in resp.answers if getattr(a, "name", None) == "model")
        self.confidence = answer.confidence
        return next((c for c in context.candidates if c.name == answer.choice), None)


# 3.3 Strands' own LLM classifier is one line: a structured-output call to a chat model.
# This wrapper only records what any strategy chose and how long it took.
class Timed(RoutingStrategy):
    def __init__(self, inner):
        self.inner, self.decisions = inner, []   # (chosen model, confidence, seconds) per request

    async def select(self, context: RoutingContext, **kwargs: Any) -> RoutingCandidate | None:
        if context.attempts:
            return await self.inner.select(context, **kwargs)
        start = time.perf_counter()
        chosen = await self.inner.select(context, **kwargs)
        self.decisions.append((chosen.name if chosen else "declined", getattr(self.inner, "confidence", None), time.perf_counter() - start))
        return chosen


async def main():
    # 3.4 Demo: the same six requests, three ways: one routed agent per classifier, each created once
    strategies = {
        "LLM classifier": Timed(ClassifierStrategy(BedrockModel(model_id="global.anthropic.claude-haiku-4-5-20251001-v1:0", region_name="us-east-1"))),
        "OpenAI Decisions": Timed(OpenAIDecisionsRoutingStrategy()),
        "Strands Decider": Timed(DeciderRoutingStrategy()),
    }
    agents = {label: Agent(model=ModelRouter(models=CANDIDATES, strategy=s), system_prompt=PROMPT, callback_handler=None)
              for label, s in strategies.items()}
    QUESTIONS = [
        ("What time zone is Tokyo in?", "routine"),
        ("Design a rollback-safe idempotency-key migration for a payments service.", "advanced"),
        ("What is the capital of Australia?", "routine"),
        ("Compare optimistic and pessimistic locking and recommend one for a high-write inventory table.", "advanced"),
        ("What is the boiling point of water in Fahrenheit?", "routine"),
        ("Plan a zero-downtime migration of a 2 TB PostgreSQL database to a new region, including rollback.", "advanced"),
    ]
    for q, label in QUESTIONS:
        print(f"\n{q}   (I would send it to: {label})")
        for name, agent in agents.items():
            await agent.invoke_async(q)
            chosen, confidence, seconds = strategies[name].decisions[-1]
            shown = "" if confidence is None else f"confidence {confidence:.2f}, "
            print(f"  {name:17}: {chosen:9} {shown}decided in {seconds * 1000:5.0f} ms")

    # 3.5 Summary
    print()
    for name, s in strategies.items():
        right = sum(1 for (_, label), (chosen, _, _) in zip(QUESTIONS, s.decisions) if chosen == label)
        median = statistics.median(seconds for _, _, seconds in s.decisions[1:]) * 1000
        print(f"{name:17}: {right}/{len(QUESTIONS)} as I would, median decision {median:.0f} ms (first call excluded)")


asyncio.run(main())
