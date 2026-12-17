"""Security checks on the synthesized HotelBookingAgentStack. Run from cdk/: pytest tests/"""

import json
import os
import sys
from pathlib import Path

import aws_cdk as cdk
import pytest
from aws_cdk.assertions import Match, Template

CDK_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(CDK_DIR))
from stack import HotelBookingAgentStack  # noqa: E402
from graphrag_stack import GraphRAGStack  # noqa: E402


@pytest.fixture(scope="module")
def template():
    # The Runtime asset is built by create_deployment_package.sh; synth only needs the file to exist.
    package = CDK_DIR.parent / "agent_files" / "deployment_package.zip"
    created = not package.exists()
    if created:
        package.write_bytes(b"")
    cwd = os.getcwd()
    os.chdir(CDK_DIR)
    try:
        yield Template.from_stack(HotelBookingAgentStack(cdk.App(), "HotelBookingAgentStack"))
    finally:
        os.chdir(cwd)
        if created:
            package.unlink()


@pytest.fixture(scope="module")
def graphrag_template():
    cwd = os.getcwd()
    os.chdir(CDK_DIR)
    try:
        yield Template.from_stack(GraphRAGStack(cdk.App(), "GraphRAGStack"))
    finally:
        os.chdir(cwd)


def _as_list(value):
    return value if isinstance(value, list) else [value]


def test_gateway_uses_iam_auth(template):
    template.has_resource_properties("AWS::BedrockAgentCore::Gateway", {"AuthorizerType": "AWS_IAM"})


def test_no_wildcard_actions_or_resources(template):
    for name, policy in template.find_resources("AWS::IAM::Policy").items():
        for statement in policy["Properties"]["PolicyDocument"]["Statement"]:
            assert all("*" not in action for action in _as_list(statement["Action"])), (name, statement)
            assert "*" not in _as_list(statement["Resource"]), (name, statement)


def test_invoke_gateway_scoped_to_gateway_arn(template):
    template.has_resource_properties("AWS::IAM::Policy", {"PolicyDocument": {"Statement": Match.array_with([
        Match.object_like({
            "Action": "bedrock-agentcore:InvokeGateway",
            "Resource": {"Fn::GetAtt": [Match.any_value(), "GatewayArn"]},
        }),
    ])}})


def test_agentcore_trust_policy_has_source_account(template):
    template.has_resource_properties("AWS::IAM::Role", {"AssumeRolePolicyDocument": {"Statement": [
        Match.object_like({
            "Principal": {"Service": "bedrock-agentcore.amazonaws.com"},
            "Condition": Match.object_like({"StringEquals": {"aws:SourceAccount": {"Ref": "AWS::AccountId"}}}),
        }),
    ]}})


def test_tool_lambdas_arm64_py313_with_own_roles(template):
    tools = {k: v for k, v in template.find_resources("AWS::Lambda::Function").items() if "Tool" in k}
    assert len(tools) == 7
    for fn in tools.values():
        assert fn["Properties"]["Runtime"] == "python3.13"
        assert fn["Properties"]["Architectures"] == ["arm64"]
    assert len({json.dumps(fn["Properties"]["Role"]) for fn in tools.values()}) == 7


def test_get_booking_is_read_only(template):
    policies = [v for k, v in template.find_resources("AWS::IAM::Policy").items() if "getbooking" in k.lower()]
    assert len(policies) == 1
    assert policies[0]["Properties"]["PolicyDocument"]["Statement"][0]["Action"] == "dynamodb:GetItem"


def test_graphrag_bedrock_scoped_and_docs_bucket_private(graphrag_template):
    statements = [s for p in graphrag_template.find_resources("AWS::IAM::Policy").values()
                  for s in p["Properties"]["PolicyDocument"]["Statement"]]
    invoke = [s for s in statements if "bedrock:InvokeModel" in _as_list(s["Action"])]
    assert invoke
    for statement in invoke:
        resources = _as_list(statement["Resource"])
        assert "*" not in resources, statement
        assert all("foundation-model/" in json.dumps(r) or "inference-profile/" in json.dumps(r) for r in resources), statement
    buckets = graphrag_template.find_resources("AWS::S3::Bucket")
    assert buckets
    for name, bucket in buckets.items():
        assert bucket["Properties"]["PublicAccessBlockConfiguration"] == {
            "BlockPublicAcls": True, "BlockPublicPolicy": True, "IgnorePublicAcls": True, "RestrictPublicBuckets": True,
        }, name
    graphrag_template.has_resource_properties("AWS::S3::BucketPolicy", {"PolicyDocument": {"Statement": Match.array_with([
        Match.object_like({"Effect": "Deny", "Condition": {"Bool": {"aws:SecureTransport": "false"}}}),
    ])}})
