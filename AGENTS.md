# AGENTS.md

Six independent demos of agent failures (hallucinated stats, wrong tools, ignored rules, false success) built with Strands Agents, plus the AgentCore demos. Each numbered folder is its own project with its own `requirements.txt`. There is no root manifest and no root test suite. `README.md` is the walkthrough. `06-agentcore-production-demo/AGENTS.md` governs that folder.

Stack: Strands Agents (1.42+ to 1.69.0, pinned per demo), Python 3.10+ for demos 00 to 05, Python 3.11+ for `06-agentcore-production-demo`, uv, AWS CDK v2 (Python), `AWS_REGION=us-east-1`.

## Commands

Run from inside the demo folder you touch.

```bash
uv venv && uv pip install -r requirements.txt   # per demo
uv run chat.py                                  # 00-agentic-fundamentals/*, or: python chat.py (03, 04, 05)
AWS_PROFILE=<profile> AWS_REGION=us-east-1 python chat.py    # 02-semantic-tools-demo, needs Bedrock
uv run python cleanup.py                        # 06-agentcore-boto3-demo, deletes its resources

# 06-agentcore-production-demo (no AWS needed for tests)
./create_deployment_package.sh                  # builds agent_files/deployment_package.zip
cd cdk && python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt
pip install pytest==9.2.0 && pytest tests/     # must pass before a CDK change is done
```

Live notebooks (`*.ipynb`) run in Jupyter, VS Code or Kiro with the demo's venv. They call Bedrock and cost tokens.

## Gotchas

- `mcp==1.30.0` is a security pin with the same comment in every demo `requirements.txt` and in `06-agentcore-boto3-demo/agent_requirements.txt`. Change the pin in all of them together, and keep the comment until Strands allows `mcp>=2.2`.
- `06-agentcore-production-demo/agent_files/requirements.txt` pins `mcp==2.3.0` on purpose: it is the deployed agent. Do not align it with the local `mcp==1.30.0`.
- `02-semantic-tools-demo/video-series` and `video-routing` say their pins mirror `02-semantic-tools-demo/requirements.txt`. Keep them in step.
- `openai>=3.26` is needed by the Decisions API, and the `strands-agents[openai]` extra pins `openai<3`. Install `strands-agents` without the extra, as the comment in `02-semantic-tools-demo/video-series/requirements.txt` says.
- `01-faq-graphrag-demo/build_graph.py` starts with `MATCH (n) DETACH DELETE n` and wipes the target Neo4j database. `BUILD_FULL=1` builds 300 hotels and calls Bedrock for each one. Without it you get the 30-hotel build. The root README's `build_graph_lite.py` does not exist.
- `06-agentcore-production-demo` and `06-agentcore-boto3-demo` use the same AgentCore Runtime name, `HotelBookingAgent`. Never deploy both in one account and region.
- The `cdk/tests` suite writes an empty `agent_files/deployment_package.zip` if it is missing, so it runs without the package build.
- `.env` files are git-ignored. Copy `.env.example` where a demo has one; never commit real values.

## Conventions

- Lambda code ships as a zip. Native dependencies are installed for ARM64 with `uv pip install --python-platform aarch64-manylinux2014 --only-binary=:all: --target=...`, as in `create_deployment_package.sh`.
- Sample resources use `RemovalPolicy.DESTROY` and least-privilege IAM (no `*` actions or resources). `cdk/tests/test_security.py` checks this.

## Boundaries

- **Always:** keep each demo runnable from its own folder. Run `pytest tests/` in `06-agentcore-production-demo/cdk` after any change to the stack or IAM.
- **Ask first:** `cdk deploy` or `cdk destroy`, `BUILD_FULL=1` or any other full Bedrock or Neo4j build, changing a pin in `requirements.txt`, adding a dependency.
- **Never:** commit `.env`, keys, account IDs, ARNs, bucket names or profile names; add Docker-based Lambdas or CDK bundling images; add a root manifest that duplicates the per-demo ones.
