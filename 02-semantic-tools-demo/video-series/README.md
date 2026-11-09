# Video — cut agent token costs with tool selection

▶ Watch the video: [Token Economics: Stop Paying for Tools Your AI Agent Doesn't Use](https://www.youtube.com/watch?v=TlB1oqed8DQ) · [1-minute Short](https://www.youtube.com/shorts/gqTmD4-wZQ0)

The code shown in the video. Same tools and hooks as the parent folder
(`../semantic_tools.py`, `../openai_decisions_demo.ipynb`), with OpenAI as the only
provider and fixed-data tools, so nothing else needs to be running (no Neo4j, no AWS).

| Part | Notebook (what's on screen) | Same code as a script | What it shows |
|---|---|---|---|
| 1 | `ep1_what_the_agent_sends.ipynb` | `ep1_what_the_agent_sends.py` | A tool's spec; a `BeforeModelCallEvent` hook; same question with 2 vs 40 tools |
| 2 | `ep2_send_only_relevant_tools.ipynb` | `ep2_send_only_relevant_tools.py` | `SemanticToolHook` swaps the top-3 tools into the tool registry per request |
| 3 | `ep3_decision_models.ipynb` | `ep3_decision_models.py` | `OpenAIToolHook`: the Decisions API (`gpt-6-luna`) picks 1 tool, and what the selector costs |

Notebook sections are numbered like the video script (1.2 … 3.8): run each cell when the
script reaches it.

```bash
uv venv && uv pip install -r requirements.txt
cp .env.example .env        # add OPENAI_API_KEY (or keep it in ../.env)
.venv/bin/python ep1_what_the_agent_sends.py

# notebooks: register the venv kernel inside the venv, then pick "video-series (.venv)"
.venv/bin/python -m ipykernel install --sys-prefix --name video-series --display-name "video-series (.venv)"
JUPYTER_PATH=.venv/share/jupyter .venv/bin/jupyter-nbconvert --to notebook --execute --inplace ep1_what_the_agent_sends.ipynb
```

Use `.venv/bin/jupyter-nbconvert`, not `python -m jupyter`: the latter can launch a global
Jupyter whose kernel imports an older `openai` without `decisions`.

Both hooks run on `BeforeInvocationEvent` (once per request, before any model call) and swap
the tools in the agent's tool registry: empty it, register only the selected tools. Strands
reads the registry before each model call, so the swapped tools are what the model receives.
Clearing `registry` and `dynamic_tools` is what `ToolRegistry.remove()` does; `remove()` is
documented and on the SDK's main branch but not in a PyPI release yet (1.62.0), so pin the SDK.

Every stand-in tool has a real description (the docstring is set before `@tool` reads it),
and look-alike tools say when to use each one. With that, 3 runs on 27-Oct-2026 gave identical
results: the right tool 6/6 for all 40 tools, vector top-3 and the decision model.
