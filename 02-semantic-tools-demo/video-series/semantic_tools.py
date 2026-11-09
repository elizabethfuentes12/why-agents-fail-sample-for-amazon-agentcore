# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
"""Video-series copy of ../semantic_tools.py — same tools, same SemanticToolHook.

Only two changes from the original:
  * the hotel / weather / booking tools return fixed data (no Neo4j, no Open-Meteo)
  * SemanticToolHook embeds with OpenAI text-embedding-3-small instead of Bedrock Nova
"""
import os

import faiss
import numpy as np
from openai import OpenAI
from strands import tool
from strands.hooks import BeforeInvocationEvent, HookProvider, HookRegistry


# ── Hotel, weather and booking tools (fixed data) ────────────────────────────
@tool
def search_hotels_by_city(city: str) -> dict:
    """Find hotels located in a given city, with their guest rating.

    Args:
        city: City name, e.g. "Barcelona".
    """
    rows = [{"name": "Cliffside Resort", "rating": 4.6}, {"name": "Harbor Inn", "rating": 4.1}]
    return {"status": "success", "content": [{"json": {"hotels": rows}}]}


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
def get_hotel_amenities(hotel: str) -> dict:
    """Get the amenities a hotel offers (pool, spa, WiFi, ...). No prices.

    Args:
        hotel: Exact hotel name.
    """
    return {"status": "success", "content": [{"json": {"amenities": ["pool", "spa", "WiFi"]}}]}


@tool
def get_current_weather(city: str) -> dict:
    """Get CURRENT weather conditions (temperature now) for a city.

    Args:
        city: City name.
    """
    return {"status": "success", "content": [{"json": {"city": city, "temperature_c": 21}}]}


@tool
def get_weather_forecast(city: str) -> dict:
    """Get the multi-day weather FORECAST (upcoming days' highs/lows) for a city.

    Args:
        city: City name.
    """
    return {"status": "success", "content": [{"json": {
        "city": city, "highs_c": [22, 24, 19, 18, 21], "lows_c": [14, 15, 12, 11, 13]}}]}


@tool
def book_hotel(hotel: str, guest_name: str, nights: int) -> dict:
    """Book a hotel room for a guest for a number of nights.

    Args:
        hotel: Exact hotel name.
        guest_name: Full name of the guest.
        nights: Number of nights.
    """
    return {"status": "success", "content": [{"json": {"booking_id": "BK-1001", "hotel": hotel,
                                                       "guest": guest_name, "nights": nights}}]}


@tool
def get_booking(booking_id: str) -> dict:
    """Look up an existing hotel booking by its booking id.

    Args:
        booking_id: The booking id.
    """
    return {"status": "success", "content": [{"json": {"booking_id": booking_id, "hotel": "Cliffside Resort"}}]}


# ── Extra travel tools (realistic stand-ins) — same as ../semantic_tools.py ──
# Look-alike pairs (convert_currency / get_exchange_rate, flight status / seats / details,
# visa / vaccination) say WHEN to use each one, so the model has a basis to choose.
def _make_tool(name, description):
    @tool(name=name, description=description)
    def f(query: str = "") -> dict:
        """Stand-in travel tool.

        Args:
            query: the request details.
        """
        return {"status": "success", "content": [{"json": {"result": f"({name} result)"}}]}
    return f


EXTRA_TOOL_DESCRIPTIONS = {
    # hotels (overlap with the hotel tools above)
    "search_hotels_by_rating": "Search hotels filtered by minimum guest rating.",
    "search_hotels_by_budget": "Search hotels within a nightly budget range.",
    "get_hotel_reviews": "Read guest reviews and written feedback for a hotel.",
    "check_hotel_availability": "Check whether a hotel has rooms free on a date.",
    "compare_hotel_prices": "Compare nightly prices across hotels in a city.",
    "get_hotel_contact": "Get a hotel's phone number and email address.",
    "get_hotel_policies": "Get a hotel's check-in, cancellation and pet policies.",
    "cancel_booking": "Cancel an existing hotel reservation by its booking id.",
    "modify_booking": "Change the dates or guest count of an existing reservation.",
    # flights
    "search_flights": "Search available flights between two cities.",
    "get_flight_prices": "Compare flight ticket prices between cities.",
    "get_flight_status": "Check whether a specific flight (by flight number) is on time, delayed or cancelled.",
    "get_flight_details": "Aircraft type, duration and route of a flight. Not its status.",
    "check_flight_availability": "How many seats are still for sale on a flight.",
    "book_flight": "Book a flight ticket for a passenger.",
    "cancel_flight": "Cancel a booked flight ticket.",
    "get_baggage_allowance": "Baggage allowance and fees for a flight/airline.",
    # ground transport
    "search_car_rentals": "Search rental cars available in a city.",
    "book_car_rental": "Book a rental car for given dates.",
    "get_public_transport": "Public transport options and routes in a city.",
    "estimate_taxi_fare": "Estimate a taxi fare between two points in a city.",
    # money
    "convert_currency": "Convert a specific amount of money into another currency (e.g. 200 USD to EUR). Use when the user gives an amount.",
    "get_exchange_rate": "Get only the current exchange rate between two currencies. Use when no amount is given.",
    "estimate_trip_budget": "Estimate a total trip budget from its components.",
    # docs & info
    "get_visa_requirements": "Whether a traveler needs a visa or passport to enter a destination country.",
    "get_travel_advisory": "Government safety travel advisory for a country.",
    "get_vaccination_requirements": "Vaccinations required to enter a country. Not visas.",
    "get_timezone": "Current local time and timezone for a city.",
    "get_points_of_interest": "Tourist attractions and sights in a city.",
    "get_restaurant_recommendations": "Restaurant recommendations in a city.",
    "translate_phrase": "Translate a short phrase into another language.",
    "get_emergency_numbers": "Local emergency phone numbers for a country.",
    "get_tipping_customs": "Tipping customs and etiquette for a country.",
}
_extra_tools = [_make_tool(name, desc) for name, desc in EXTRA_TOOL_DESCRIPTIONS.items()]

ALL_TOOLS = [
    search_hotels_by_city, get_hotel_room_rates, get_hotel_amenities,
    get_current_weather, get_weather_forecast,
    book_hotel, get_booking,
    *_extra_tools,
]


# ── The harness: semantic tool selection as a hook (same as ../semantic_tools.py) ──
class SemanticToolHook(HookProvider):
    """Trim the agent's tools to the top-k most relevant to each request.

    The agent is created with ALL tools. Before each invocation this hook reads
    the user's message, finds the top-k tools by FAISS similarity over tool
    name+description, and replaces the agent's tool_registry with just those.
    """

    def __init__(self, tools, top_k=3):
        self.tools = tools
        self.top_k = top_k
        self._openai = OpenAI(api_key=os.environ["OPENAI_API_KEY"])
        self.embed_tokens = 0
        texts = [f"{t.tool_name}: {t.tool_spec['description']}" for t in tools]
        vecs = np.array([self._embed(t) for t in texts], dtype="float32")
        self._index = faiss.IndexFlatL2(vecs.shape[1])
        self._index.add(vecs)
        self.last_selected = []

    def _embed(self, text):
        r = self._openai.embeddings.create(model="text-embedding-3-small", input=text)
        self.embed_tokens += r.usage.total_tokens
        return r.data[0].embedding

    def select(self, query):
        _, idx = self._index.search(np.array([self._embed(query)], dtype="float32"), self.top_k)
        return [self.tools[i] for i in idx[0]]

    def register_hooks(self, registry: HookRegistry) -> None:
        registry.add_callback(BeforeInvocationEvent, self._trim)

    def _trim(self, event: BeforeInvocationEvent) -> None:
        msgs = event.messages or getattr(event.agent, "messages", [])
        query = ""
        for m in reversed(msgs):
            if m.get("role") == "user":
                query = "".join(b.get("text", "") for b in m.get("content", []))
                break
        if not query:
            return
        selected = self.select(query)
        self.last_selected = [t.tool_name for t in selected]
        # Swap in the agent's tool registry: empty it, then register only the selected tools.
        # Clearing these two dicts is what ToolRegistry.remove() does (documented, on the SDK's
        # main branch, not yet released as of strands-agents 1.62.0). Messages are untouched.
        reg = event.agent.tool_registry
        reg.registry.clear()
        reg.dynamic_tools.clear()
        for t in selected:
            reg.register_tool(t)


def tools_used(agent, since=0):
    """Names of the tools the agent called in agent.messages[since:] (display helper, not part of the harness)."""
    return [b["toolUse"]["name"] for m in agent.messages[since:] for b in m.get("content", []) if "toolUse" in b]


# ── The decision-model selector as a hook (from ../openai_decisions_demo.ipynb) ──
# Moved from BeforeModelCallEvent to BeforeInvocationEvent so it runs once per request;
# selector_tokens counts what the Decisions API reads.
BY_NAME = {t.tool_name: t for t in ALL_TOOLS}
TOOL_CHOICES = [{"value": t.tool_name, "description": t.tool_spec["description"]} for t in ALL_TOOLS]


def latest_user_text(messages):
    for m in reversed(messages):
        if m.get("role") == "user":
            return "".join(b.get("text", "") for b in m.get("content", []) if "text" in b)
    return ""


async def openai_select_tool(query):
    from openai import AsyncOpenAI
    oai = AsyncOpenAI(api_key=os.environ["OPENAI_API_KEY"])
    resp = await oai.decisions.create(
        model="gpt-6-luna", input=query,
        questions=[{"type": "choice", "name": "tool",
                    "instructions": "Which tool answers this request?", "choices": TOOL_CHOICES}],
    )
    answer = next(a for a in resp.answers if getattr(a, "name", None) == "tool")
    return BY_NAME[answer.choice], answer.confidence, resp.usage.input_tokens


class OpenAIToolHook(HookProvider):
    """Ask the OpenAI Decisions API which ONE tool answers the request, and give the agent only that one."""

    def __init__(self):
        self.last = None
        self.selector_tokens = 0

    def register_hooks(self, registry: HookRegistry) -> None:
        registry.add_callback(BeforeInvocationEvent, self._before_invocation)

    async def _before_invocation(self, event: BeforeInvocationEvent) -> None:
        q = latest_user_text(event.messages or [])
        if not q:
            return
        tool, conf, tokens = await openai_select_tool(q)
        self.last = (tool.tool_name, conf)
        self.selector_tokens += tokens
        # Same swap as SemanticToolHook: empty the agent's tool registry, register the one tool.
        reg = event.agent.tool_registry
        reg.registry.clear()
        reg.dynamic_tools.clear()
        reg.register_tool(tool)
