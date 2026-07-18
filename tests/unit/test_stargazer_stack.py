import json

import aws_cdk as cdk
import pytest
from aws_cdk.assertions import Match, Template

from stargazer_infra.stargazer_stack import StargazerStack

CONTEXT = {
    "stargazer:latitude": "37.7749",
    "stargazer:longitude": "-122.4194",
    "stargazer:timezone": "America/Los_Angeles",
    "stargazer:notification_email": "you@example.com",
    "stargazer:min_free_block_minutes": "30",
    "stargazer:google_oauth_secret_name": "stargazer/google-oauth",
    "stargazer:astronomy_api_secret_name": "stargazer/astronomy-api",
}


@pytest.fixture(scope="module")
def template():
    app = cdk.App(context=CONTEXT)
    stack = StargazerStack(app, "TestStargazerStack")
    return Template.from_stack(stack)


def test_creates_one_lambda_per_signal_collector_and_stage(template):
    template.resource_count_is("AWS::Lambda::Function", 5)


def test_creates_state_machine_and_daily_scheduler(template):
    template.resource_count_is("AWS::StepFunctions::StateMachine", 1)
    template.has_resource_properties(
        "AWS::Scheduler::Schedule",
        {
            "ScheduleExpression": "cron(0 9 * * ? *)",
            "ScheduleExpressionTimezone": "America/Los_Angeles",
        },
    )


def test_sns_topic_has_email_subscription(template):
    template.resource_count_is("AWS::SNS::Topic", 1)
    template.has_resource_properties(
        "AWS::SNS::Subscription", {"Protocol": "email", "Endpoint": "you@example.com"}
    )


def test_compose_lambda_role_is_scoped_to_nova_micro_only(template):
    # The Resource value is an Fn::Join intrinsic (region/partition are
    # tokens), so assert on its serialized form rather than matching a
    # literal string.
    policies = template.find_resources(
        "AWS::IAM::Policy",
        {"Properties": {"PolicyDocument": {"Statement": [{"Action": "bedrock:InvokeModel"}]}}},
    )
    assert len(policies) == 1
    (policy,) = policies.values()
    statement = policy["Properties"]["PolicyDocument"]["Statement"][0]
    assert "foundation-model/amazon.nova-micro-v1:0" in json.dumps(statement["Resource"])


def test_two_secrets_each_scoped_to_their_one_lambda(template):
    # Google OAuth (Calendar) and AstronomyAPI (Sky Objects) each get their
    # own secret, each granted only to the Lambda that needs it.
    secrets = template.find_resources("AWS::SecretsManager::Secret")
    assert len(secrets) == 2

    for policy_logical_id in (
        "CalendarCheckFunctionServiceRoleDefaultPolicy",
        "SkyObjectsCheckFunctionServiceRoleDefaultPolicy",
    ):
        matches = template.find_resources(
            "AWS::IAM::Policy",
            {
                "Properties": {
                    "PolicyDocument": Match.object_like(
                        {
                            "Statement": Match.array_with(
                                [
                                    Match.object_like(
                                        {"Action": Match.array_with(["secretsmanager:GetSecretValue"])}
                                    )
                                ]
                            )
                        }
                    )
                }
            },
        )
        assert any(policy_logical_id in name for name in matches), f"no scoped secret policy for {policy_logical_id}"


def test_weather_lambda_has_no_extra_iam_policy(template):
    # Only CloudWatch Logs (attached to the default execution role, not a
    # separate managed/inline policy) -- Weather doesn't call any AWS API
    # beyond logging, so it shouldn't get an AWS::IAM::Policy of its own.
    all_policies = template.find_resources("AWS::IAM::Policy")
    policy_names = list(all_policies.keys())
    assert not any("WeatherCheckFunction" in name for name in policy_names)
