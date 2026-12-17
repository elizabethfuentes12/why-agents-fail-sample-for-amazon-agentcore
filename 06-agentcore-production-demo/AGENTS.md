# AGENTS.md: Demo 06, AgentCore production demo

Hotel booking agent (Strands Agents on Amazon Bedrock AgentCore Runtime) that calls 7 Lambda tools through an AgentCore Gateway (MCP). Hard hooks in the agent enforce payment-before-confirm and the 48h cancellation window.

## Structure

- `agent_files/booking_agent.py`: Runtime entrypoint. Signs Gateway calls with SigV4 (`mcp-proxy-for-aws`, service `bedrock-agentcore`). `MODEL_ID` comes from the Runtime env.
- `agent_files/requirements.txt`: pinned deps for the Runtime package.
- `cdk/stack.py`: DynamoDB tables, Runtime role, Bedrock permission (one inference profile), `InvokeGateway` scoped to this gateway ARN.
- `cdk/agentcore/agentcore_gateway.py`: Gateway with `AWS_IAM` authorizer, one Lambda per tool, one least-privilege role per Lambda.
- `cdk/agentcore/agentcore_role.py`: Runtime/Gateway role; trust policy limited by `aws:SourceAccount` and `aws:SourceArn`.
- `cdk/tests/test_security.py`: synth-time security checks (no AWS access needed).
- `lambda_tools/<tool>/`: Lambda code. `book_hotel` uses one DynamoDB transaction (room decrement plus booking write).
- `tool_schemas/tools.json`, `seed_data.py`, `local_tools.py`, `test_agent_local.ipynb`.

## Commands

- Tests: `cd cdk && python3 -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt pytest==9.2.0 && pytest tests/`
- Package agent (no Docker, uv builds arm64 wheels): `./create_deployment_package.sh`
- Optional GraphRAG stack: `./create_graphrag_packages.sh`, then `cd cdk && INCLUDE_GRAPHRAG=1 cdk deploy GraphRAGStack` (docs come from `../01-faq-graphrag-demo/hotel-faqs.zip`)
- Deploy: `cd cdk && cdk deploy HotelBookingAgentStack`; seed (18 hotels, 6 rules): `AWS_DEFAULT_REGION=us-east-1 python seed_data.py`
- Destroy: `cdk destroy HotelBookingAgentStack`

## Environment

Python 3.11+, uv, AWS CDK v2, AWS credentials via `AWS_PROFILE` (never write profile names or account IDs in the repo). Needs Bedrock access to Claude Sonnet 4.6 (`global.anthropic.claude-sonnet-4-6`).

## Conventions and gotchas

- Gateway auth is `AWS_IAM`. Unsigned requests get HTTP 401. Callers need `bedrock-agentcore:InvokeGateway` on the gateway ARN. Do not go back to `NONE`.
- Do not add `*` actions or resources to IAM policies; `test_no_wildcard_actions_or_resources` fails on it.
- Tool names through the Gateway look like `book-hotel___book_hotel`.
- The Runtime name `HotelBookingAgent` is fixed in `agentcore_runtime.py`. If a previous runtime with that name is stuck in `DELETE_FAILED` or still exists, `cdk deploy` fails with `AlreadyExists`. Delete the old runtime or change the name. `06-agentcore-boto3-demo` uses the same name, so never keep both deployed in one account and region.

## State

- PR #1 verified on a real deploy: unsigned call returns 401, SigV4 call lists 8 tools, full booking lifecycle through the Gateway succeeds with the per-tool roles, and the Runtime answers a prompt end to end. Stack destroyed afterwards.
