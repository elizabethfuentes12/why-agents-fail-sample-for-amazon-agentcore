# Video — route your AI agent to the right model with a decision model

The code shown in the video. Strands Agents `ModelRouter` + a `RoutingStrategy` whose `select` asks a
decision model which model should serve each request: the OpenAI Decisions API (`gpt-6-luna`), Strands
Decider 2B (open source, local), or — for comparison — Strands' own LLM `ClassifierStrategy`.
Companion to the blog post "How to use the OpenAI Decisions API with Strands Agents" and to
`../openai_decisions_demo.ipynb` / `../model_routing_decision.ipynb`.

| Part | Notebook (what's on screen) | Same code as a script | What it shows |
|---|---|---|---|
| 1 | `ep1_two_models_one_agent.ipynb` | `ep1_two_models_one_agent.py` | Two Bedrock models, list prices, the same four requests on each; a `ModelRouter` and what a `RoutingStrategy` is asked |
| 2 | `ep2_decision_model_picks_the_model.ipynb` | `ep2_decision_model_picks_the_model.py` | The Decisions API `choice` call, the routing strategy, six requests: always-advanced vs routed |
| 3 | `ep3_strands_decider_and_classifier.ipynb` | `ep3_strands_decider_and_classifier.py` | Strands Decider 2B on the laptop; the same six requests through three classifiers |
| — | (not on screen) `benchmark_routing.py` | | 20 hand-labelled requests × 3 repetitions × 3 classifiers: accuracy, decision latency |

Notebook sections are numbered like the video script (1.2 … 3.5): run each cell when the script reaches it.

```bash
uv venv --python 3.11 && uv pip install -r requirements.txt
uv pip install strands-decider            # Part 3 + benchmark; pulls torch, first run downloads the weights
cp .env.example .env                      # add OPENAI_API_KEY (or keep it in ../.env)
export AWS_PROFILE=<profile> AWS_REGION=us-east-1     # Bedrock access: Amazon Nova Lite, Claude Haiku 4.5
.venv/bin/python ep1_two_models_one_agent.py

# notebooks: register the venv kernel inside the venv, then pick "video-routing (.venv)"
.venv/bin/python -m ipykernel install --sys-prefix --name video-routing --display-name "video-routing (.venv)"
JUPYTER_PATH=.venv/share/jupyter .venv/bin/jupyter-nbconvert --to notebook --execute --inplace ep1_two_models_one_agent.ipynb
```

Use `.venv/bin/jupyter-nbconvert`, not `python -m jupyter` (a global Jupyter can run a kernel with an older `openai`).

Notes
- `openai>=3.26` is needed for `client.decisions`; `strands-agents[openai]` pins `openai<3`, so install `strands-agents`
  without the extra (this requirements file does).
- Strands Decider runs on `device="mps"` (Apple silicon) in Part 3; use `"cpu"` or `"cuda"` elsewhere. The checkpoint is
  `StrandsAgents/strands-decider-2B-qwen3.5-v1-2610`, the current reference model in the strands-decider repo.
- `ModelRouter` / `RoutingStrategy` / `ClassifierStrategy` are marked provisional in Strands 1.58.0 ("The API is provisional
  and may change before it is finalized"): pin the SDK.
- List prices are in `ep1`: AWS Price List API, Amazon Bedrock, us-east-1, on-demand, 30-Oct-2026 (Nova Lite $0.06 / $0.24 per 1M
  input / output tokens; Claude Haiku 4.5 global $1.00 / $5.00). Decisions on `gpt-6-luna`: $0.10 per 1M input tokens, output not charged.
- Answers are not deterministic (no temperature set): token counts and which words each model writes move between runs.
