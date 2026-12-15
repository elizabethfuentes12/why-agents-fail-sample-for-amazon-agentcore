# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
"""Route, fail over, and enforce a tenant model policy with one ModelRouter.

One agent, one tool set, one tracing setup. The router's strategy does three jobs:

1. Route: easy requests go to a fast model, hard ones to a stronger model, code to Amazon Ergo-1.0
   (ClassifierStrategy).
2. Fail over: when Amazon Bedrock fails, the next call moves to OpenAI (FallbackStrategy), and the
   conversation, including earlier tool calls, carries over because candidates are stateless.
3. Tenant policy: each candidate declares its provider and inference scope in metadata. The strategy
   only offers a tenant the candidates its policy allows, and refuses the call with an audit record
   when none is allowed. The policy also applies on failover, so a regulated tenant never falls
   back to an external API.

The policy lives in the routing strategy, not in a BeforeModelCallEvent hook: the router picks the
model after that hook runs, so a hook cannot see which model will serve the call.

Run:  AWS_PROFILE=<profile> .venv/bin/python model_routing_tenant_policy.py   (needs OPENAI_API_KEY in .env)
"""
import json
import logging
import os
import tempfile
from dataclasses import replace
from os import linesep
from typing import Any

from dotenv import load_dotenv
from strands import Agent, tool
from strands.models import (
    BedrockModel,
    ClassifierStrategy,
    FallbackStrategy,
    ModelRouter,
    RoutingCandidate,
    RoutingContext,
)
from strands.models.openai import OpenAIModel
from strands.telemetry import StrandsTelemetry

load_dotenv()
logging.basicConfig(format="%(levelname)s | %(name)s | %(message)s")
logging.getLogger("strands.models.routing").setLevel(logging.INFO)
audit_log = logging.getLogger("tenant_policy")
audit_log.setLevel(logging.INFO)

# One tracing setup for every model the router can pick: spans go to a local JSONL file
TRACE_FILE = os.path.join(tempfile.gettempdir(), "tenant_policy_traces.jsonl")
trace_out = open(TRACE_FILE, "wt")
StrandsTelemetry().setup_console_exporter(out=trace_out, formatter=lambda span: span.to_json(indent=None) + linesep)

# Four candidates: three on Amazon Bedrock, one external backup on OpenAI
FAST = BedrockModel(model_id="us.amazon.nova-lite-v1:0", region_name="us-east-1")
STRONG = BedrockModel(model_id="global.anthropic.claude-haiku-4-5-20251001-v1:0", region_name="us-east-1")
BACKUP = OpenAIModel(model_id="gpt-4.1-mini")
# Ergo always reasons and reasoning tokens count toward max_tokens; below 8192 the answer can come back empty
ERGO = BedrockModel(model_id="global.amazon.ergo-1.0", region_name="us-east-1", max_tokens=8192)
CANDIDATES = [
    RoutingCandidate(FAST, name="fast", description="Short factual questions and routine lookups.",
                     metadata={"provider": "bedrock", "inference": "us", "role": "primary"}),
    RoutingCandidate(STRONG, name="strong", description="Multi-step reasoning, systems design, trade-off analysis.",
                     metadata={"provider": "bedrock", "inference": "global", "role": "primary"}),
    RoutingCandidate(BACKUP, name="backup", description="Backup when Amazon Bedrock is unavailable.",
                     metadata={"provider": "openai", "inference": "external", "role": "backup"}),
    # Declared after the backup so failover order (Bedrock -> OpenAI) is unchanged
    RoutingCandidate(ERGO, name="code", description="Writing, reviewing, or debugging code.",
                     metadata={"provider": "bedrock", "inference": "global", "role": "primary"}),
]

# Which candidates each tenant may use
TENANT_POLICIES = {
    "acme": {"providers": {"bedrock", "openai"}, "inference": {"us", "global", "external"}},
    "regulated-bank": {"providers": {"bedrock"}, "inference": {"us"}},   # regional inference, no external APIs
    "eu-health": {"providers": {"bedrock"}, "inference": {"eu"}},        # nothing in this router qualifies
    "acme-dev": {"providers": {"bedrock"}, "inference": {"global"}},     # internal developers, Bedrock only
}


class TenantPolicyError(Exception):
    """The tenant's policy allows none of the router's candidates."""


class TenantPolicyStrategy:
    """Offers each tenant only the candidates its policy allows, then classifies or falls back."""

    def __init__(self, classifier: ClassifierStrategy, policies: dict[str, dict[str, set[str]]]) -> None:
        self._classifier = classifier
        self._fallback = FallbackStrategy()
        self._policies = policies
        self.audit = []   # one record per routing decision

    def _allowed(self, tenant: str, candidate: RoutingCandidate) -> bool:
        policy = self._policies.get(tenant)
        return (policy is not None and candidate.metadata["provider"] in policy["providers"]
                and candidate.metadata["inference"] in policy["inference"])

    async def select(self, context: RoutingContext, **kwargs: Any) -> RoutingCandidate | None:
        tenant = context.invocation_state.get("tenant", "<none>")
        allowed = [c for c in context.candidates if self._allowed(tenant, c)]
        denied = [c.name for c in context.candidates if c not in allowed]
        if not allowed:
            self.audit.append({"tenant": tenant, "decision": "refused", "denied": denied})
            audit_log.warning("tenant=<%s>, denied=<%s> | no model allowed, refusing the call", tenant, denied)
            raise TenantPolicyError(f"tenant {tenant!r} is not allowed to use any configured model")

        scoped = replace(context, candidates=allowed)
        if context.attempts:
            choice = await self._fallback.select(scoped, **kwargs)   # after a failure: next allowed candidate
            step = "failover"
        else:
            primaries = [c for c in allowed if c.metadata["role"] == "primary"] or allowed
            choice = primaries[0] if len(primaries) == 1 else await self._classifier.select(
                replace(scoped, candidates=primaries), **kwargs)
            choice = choice or primaries[0]   # a decline would serve the router default, which may be denied
            step = "route"
        self.audit.append({"tenant": tenant, "decision": step, "model": choice.name if choice else None,
                           "denied": denied})
        audit_log.info("tenant=<%s>, step=<%s>, model=<%s>, denied=<%s> | routing decision",
                       tenant, step, choice.name if choice else None, denied)
        return choice


@tool
def lookup_order(order_id: str) -> dict:
    """Look up the status of a customer order by its id, such as A-1001."""
    orders = {"A-1001": {"status": "shipped", "carrier": "UPS", "eta": "Nov 6"},
              "A-1002": {"status": "processing", "carrier": None, "eta": "Nov 9"}}
    return orders.get(order_id, {"status": "not found"})


# The classifier runs on a regional (us.) profile, so a regulated tenant's request never leaves the region
classifier = ClassifierStrategy(BedrockModel(model_id="us.anthropic.claude-haiku-4-5-20251001-v1:0",
                                             region_name="us-east-1", max_tokens=64, streaming=False,
                                             temperature=0))
strategy = TenantPolicyStrategy(classifier, TENANT_POLICIES)
router = ModelRouter(models=CANDIDATES, strategy=strategy)
PROMPT = ("You are a support assistant for an online store. Use lookup_order for order status. For other "
          "questions, give your best recommendation. Keep answers to three sentences or fewer.")

# One agent per tenant conversation, created once; the tenant travels in invocation_state
agents = {tenant: Agent(model=router, tools=[lookup_order], system_prompt=PROMPT, callback_handler=None)
          for tenant in TENANT_POLICIES}


def ask(tenant: str, question: str) -> None:
    print(f"\n[{tenant}] {question}")
    try:
        result = agents[tenant](question, invocation_state={"tenant": tenant})
        print(f"  answer: {str(result).strip()[:160]!r}")
    except Exception as error:
        print(f"  refused: {type(error).__name__}: {error}")


print("=== 1. Route: easy and hard requests, same agent ===")
ask("acme", "What is the status of order A-1001?")
ask("acme", "Order A-1001 arrived damaged. The customer wants either a full refund or a replacement shipped "
           "overnight. Compare both options for cost and customer trust, and recommend one.")

print("\n=== 2. Tenant policy: same router, different tenants ===")
ask("regulated-bank", "What is the status of order A-1002?")
ask("eu-health", "What is the status of order A-1001?")
ask("acme-dev", "Write a Python function that checks an order id has the form A- followed by four digits.")

print("\n=== 3. Fail over across providers, conversation kept ===")
ask("acme", "Check order A-1002 too.")   # served on Amazon Bedrock, adds a tool call to the history
# Simulate an Amazon Bedrock outage: every Bedrock candidate now point at a model id that does not exist
for model in (FAST, STRONG, ERGO):
    model.update_config(model_id="us.amazon.model-that-does-not-exist-v1:0")
ask("acme", "Which of the two orders I asked about arrives first? Look up A-1001 again to confirm.")
ask("regulated-bank", "What is the status of order A-1001?")   # no allowed fallback: the error surfaces

print("\n=== Audit records ===")
for record in strategy.audit:
    print(" ", record)

trace_out.close()
print(f"\n=== Model calls in {TRACE_FILE} ===")
with open(TRACE_FILE) as spans:
    for line in spans:
        span = json.loads(line)
        model_id = span["attributes"].get("gen_ai.request.model")
        if model_id and span["name"] == "chat":
            print(f"  {span['status']['status_code']:5} {model_id}")
