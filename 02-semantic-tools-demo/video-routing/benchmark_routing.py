# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
"""Benchmark (not on screen): which classifier should pick the model?

20 requests labelled by hand (10 routine lookups, 10 multi-step design/analysis), routed three ways by the same
ModelRouter + Agent:
  * llm        — Strands' built-in ClassifierStrategy (structured output from Claude Haiku 4.5 on Bedrock)
  * openai     — the OpenAI Decisions API (gpt-6-luna), one `choice` question
  * decider    — Strands Decider 2B, local (DECIDER_DEVICE=cpu|mps, default cpu)

For every request it records the chosen candidate, the confidence (decision models only) and how long the
decision took (inside `select`). Writes benchmark_routing_results.json and prints the summary table.

Run:  AWS_PROFILE=<profile> .venv/bin/python benchmark_routing.py [repetitions]   (default 3)
"""
import asyncio
import json
import logging
import os
import statistics
import sys
import time
from typing import Any

os.environ.setdefault("OTEL_SDK_DISABLED", "true")
os.environ.setdefault("AWS_REGION", "us-east-1")

from dotenv import load_dotenv

load_dotenv()
load_dotenv("../.env")

from openai import AsyncOpenAI
from strands import Agent
from strands.models import BedrockModel, ModelRouter, RoutingCandidate, RoutingContext, RoutingStrategy
from strands.models.routing import ClassifierStrategy
from strands_decider.infer import load_engine
from strands_decider.schema import ChoiceQuestion

REGION = os.environ["AWS_REGION"]
DEVICE = os.environ.get("DECIDER_DEVICE", "cpu")
CHECKPOINT = "StrandsAgents/strands-decider-2B-qwen3.5-v1-2610"
PROMPT = "You are a helpful assistant. Keep answers to three sentences or fewer."

# label: routine (single-fact lookup) or advanced (multi-step design / analysis) — labelled by hand
REQUESTS = [
    ("What time zone is Tokyo in?", "routine"),
    ("What is the capital of Australia?", "routine"),
    ("How many days does February have in a leap year?", "routine"),
    ("Convert 5 kilometers to miles.", "routine"),
    ("What does HTTP stand for?", "routine"),
    ("Who wrote Don Quixote?", "routine"),
    ("What is the boiling point of water in Fahrenheit?", "routine"),
    ("How do you say good morning in Spanish?", "routine"),
    ("What is the plural of cactus?", "routine"),
    ("How many ounces are in a pound?", "routine"),
    ("Design a rollback-safe idempotency-key migration for a payments service.", "advanced"),
    ("Compare optimistic and pessimistic locking and recommend one for a high-write inventory table.", "advanced"),
    ("Plan a zero-downtime migration of a 2 TB PostgreSQL database to a new region, including rollback.", "advanced"),
    ("Review a payment webhook retry policy with five retries, a fixed one-second delay and no jitter, and explain the failure modes it misses.", "advanced"),
    ("Propose a caching strategy for a read-heavy API with strict consistency requirements and explain the trade-offs.", "advanced"),
    ("Write a step-by-step incident response plan for an API key leaked in a public repository.", "advanced"),
    ("Explain why a distributed lock on a single Redis node can fail and design a safer alternative.", "advanced"),
    ("Design a schema and indexing strategy for a multi-tenant audit log that must answer queries over three years of data.", "advanced"),
    ("A Python service leaks 50 MB of memory per hour: outline a systematic investigation plan with the likely causes.", "advanced"),
    ("Compare event sourcing with a CRUD model for an order system and recommend one, with a migration path.", "advanced"),
]
CANDIDATES = {
    "routine": "Short factual questions and routine lookups.",
    "advanced": "Multi-step reasoning, systems design, trade-off analysis.",
}


class Warnings(logging.Handler):
    """Collect the SDK's own warnings (e.g. a classifier that declined)."""

    def __init__(self):
        super().__init__(logging.WARNING)
        self.records = []

    def emit(self, record):
        self.records.append(record.getMessage() + (f" | {record.exc_info[1]!r}" if record.exc_info else ""))


WARNINGS = Warnings()
logging.getLogger("strands").addHandler(WARNINGS)


def latest_user_text(messages):
    for m in reversed(messages):
        if m.get("role") == "user":
            return "".join(b.get("text", "") for b in m.get("content", []) if "text" in b)
    return ""


def candidates():
    # advanced first on purpose: a declined choice makes the router serve the FIRST candidate, so it should be the safe one
    return [
        RoutingCandidate(BedrockModel(model_id="global.anthropic.claude-haiku-4-5-20251001-v1:0", region_name=REGION),
                         name="advanced", description=CANDIDATES["advanced"]),
        RoutingCandidate(BedrockModel(model_id="us.amazon.nova-lite-v1:0", region_name=REGION), name="routine",
                         description=CANDIDATES["routine"]),
    ]


class OpenAIDecisionsStrategy(RoutingStrategy):
    def __init__(self):
        self.oai = AsyncOpenAI(api_key=os.environ["OPENAI_API_KEY"])
        self.confidence = None

    async def select(self, context: RoutingContext, **kwargs: Any):
        if context.attempts:
            return None
        choices = [{"value": c.name, "description": c.description or c.name} for c in context.candidates]
        resp = await self.oai.decisions.create(
            model="gpt-6-luna", input=latest_user_text(context.messages),
            questions=[{"type": "choice", "name": "model", "instructions": "Which model should handle this request?",
                        "choices": choices}])
        answer = next(a for a in resp.answers if getattr(a, "name", None) == "model")
        self.confidence = answer.confidence
        return next((c for c in context.candidates if c.name == answer.choice), None)


class DeciderStrategy(RoutingStrategy):
    def __init__(self):
        self.engine = load_engine(CHECKPOINT, device=DEVICE)
        self.confidence = None

    async def select(self, context: RoutingContext, **kwargs: Any):
        if context.attempts:
            return None
        criteria = {c.name: c.description or c.name for c in context.candidates}
        question = ChoiceQuestion(instructions="Which model should handle this request?", criteria=criteria)
        resp = await asyncio.to_thread(self.engine.ask, latest_user_text(context.messages), {"model": question})
        answer = resp.answers["model"]
        self.confidence = answer.confidence
        return next((c for c in context.candidates if c.name == answer.choice), None)


class Timed(RoutingStrategy):
    """Benchmark-only wrapper: records the choice, the confidence and the decision time of any strategy."""

    def __init__(self, inner):
        self.inner, self.log = inner, []

    async def select(self, context: RoutingContext, **kwargs: Any):
        if context.attempts:
            return await self.inner.select(context, **kwargs)
        start = time.perf_counter()
        chosen = await self.inner.select(context, **kwargs)
        ms = (time.perf_counter() - start) * 1000
        # a declined choice (None) makes the router serve its default model: the first candidate, "routine"
        self.log.append({"chosen": chosen.name if chosen else "declined", "confidence": getattr(self.inner, "confidence", None), "ms": ms})
        return chosen


async def run(name, make_inner, reps):
    rows = []
    for rep in range(reps):
        strategy = Timed(make_inner())
        agent = Agent(model=ModelRouter(models=candidates(), strategy=strategy), system_prompt=PROMPT, callback_handler=None)
        for i, (question, label) in enumerate(REQUESTS):
            await agent.invoke_async(question)
            d = strategy.log[-1]
            rows.append({"selector": name, "rep": rep, "i": i, "label": label, **d})
        print(f"  {name} rep {rep + 1}/{reps} done", flush=True)
    return rows


async def main():
    reps = int(sys.argv[1]) if len(sys.argv) > 1 else 3
    decider = DeciderStrategy()          # load the 2B once; every repetition reuses it
    selectors = {
        "llm (ClassifierStrategy, Haiku 4.5)": lambda: ClassifierStrategy(
            BedrockModel(model_id="global.anthropic.claude-haiku-4-5-20251001-v1:0", region_name=REGION)),
        "openai (Decisions API, gpt-6-luna)": OpenAIDecisionsStrategy,
        f"decider (Strands Decider 2B, {DEVICE})": lambda: decider,
    }
    rows = []
    for name, make in selectors.items():
        rows += await run(name, make, reps)
    json.dump({"rows": rows, "warnings": WARNINGS.records}, open(f"benchmark_routing_results_{DEVICE}.json", "w"), indent=1)

    print(f"\n{len(REQUESTS)} requests x {reps} repetitions per selector (first call of each selector excluded from latency)")
    for name in selectors:
        r = [x for x in rows if x["selector"] == name]
        right = sum(1 for x in r if x["chosen"] == x["label"])
        declined = sum(1 for x in r if x["chosen"] == "declined")
        lat = [x["ms"] for x in r if not (x["rep"] == 0 and x["i"] == 0)]
        miss = [(x["i"], x["label"], x["chosen"], None if x["confidence"] is None else round(x["confidence"], 2)) for x in r if x["chosen"] != x["label"]]
        print(f"{name:42s} right {right}/{len(r)} ({100 * right / len(r):.0f}%)  decision median {statistics.median(lat):6.0f} ms  "
              f"p95 {sorted(lat)[int(0.95 * len(lat))]:6.0f} ms  max {max(lat):6.0f} ms")
        if declined:
            print(f"    declined {declined}x (the router then serves its default model, the first candidate: 'advanced')")
        if miss:
            print("    not the label:", sorted(set(miss))[:8])
    print("\nSDK warnings:", len(WARNINGS.records))
    for w in sorted(set(WARNINGS.records))[:5]:
        print("   ", w[:300])
    print()
    for name in selectors:
        c = [x["confidence"] for x in rows if x["selector"] == name and x["confidence"] is not None]
        if c:
            print(f"{name:42s} confidence: min {min(c):.2f}  median {statistics.median(c):.2f}")


asyncio.run(main())
