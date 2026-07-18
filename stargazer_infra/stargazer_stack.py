"""CDK stack for the stargazing agent.

EventBridge Scheduler (daily, timezone-aware) -> Step Functions state machine:
    Parallel(weather, sky objects, calendar) -> Decision Lambda -> Choice
        PASS -> Compose Lambda (Bedrock Nova Micro) -> SNS publish
        else -> Succeed, no notification

Built with the Step Functions Chain API directly (not a hand-authored ASL
JSON file) so Lambda ARNs and IAM grants stay in sync automatically.
"""

import aws_cdk as cdk
from aws_cdk import Duration, Stack
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_scheduler as scheduler
from aws_cdk import aws_secretsmanager as secretsmanager
from aws_cdk import aws_sns as sns
from aws_cdk import aws_sns_subscriptions as subscriptions
from aws_cdk import aws_stepfunctions as sfn
from aws_cdk import aws_stepfunctions_tasks as tasks
from constructs import Construct

BEDROCK_NOVA_MICRO_MODEL_ID = "amazon.nova-micro-v1:0"
LAMBDA_RUNTIME = lambda_.Runtime.PYTHON_3_12
LAMBDA_TIMEOUT = Duration.seconds(20)


class StargazerStack(Stack):
    def __init__(self, scope: Construct, construct_id: str, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        latitude = self.node.try_get_context("stargazer:latitude")
        longitude = self.node.try_get_context("stargazer:longitude")
        timezone_name = self.node.try_get_context("stargazer:timezone")
        notification_email = self.node.try_get_context("stargazer:notification_email")
        min_free_block_minutes = self.node.try_get_context("stargazer:min_free_block_minutes")
        google_oauth_secret_name = self.node.try_get_context("stargazer:google_oauth_secret_name")
        astronomy_api_secret_name = self.node.try_get_context("stargazer:astronomy_api_secret_name")

        topic = sns.Topic(self, "StargazingTopic", display_name="Stargazing Agent")
        topic.add_subscription(subscriptions.EmailSubscription(notification_email))

        # Placeholder value only -- overwrite immediately after deploy with the
        # real refresh token from scripts/provision_google_oauth.py. Never a
        # real credential at synth/deploy time, so unsafe_plain_text is safe here.
        google_oauth_secret = secretsmanager.Secret(
            self,
            "GoogleOAuthSecret",
            secret_name=google_oauth_secret_name,
            description="Google Calendar OAuth client/refresh token for the stargazing agent. "
            "Populate via `aws secretsmanager put-secret-value` after running "
            "scripts/provision_google_oauth.py -- see README.",
            secret_string_value=cdk.SecretValue.unsafe_plain_text(
                '{"client_id":"REPLACE_ME","client_secret":"REPLACE_ME","refresh_token":"REPLACE_ME"}'
            ),
        )

        # Placeholder value only -- overwrite with the real AstronomyAPI
        # Application ID/Secret via `aws secretsmanager put-secret-value`.
        astronomy_api_secret = secretsmanager.Secret(
            self,
            "AstronomyApiSecret",
            secret_name=astronomy_api_secret_name,
            description="AstronomyAPI.com Application ID/Secret (Basic Auth) for planet/moon "
            "position data -- see README for how to populate it.",
            secret_string_value=cdk.SecretValue.unsafe_plain_text(
                '{"application_id":"REPLACE_ME","application_secret":"REPLACE_ME"}'
            ),
        )

        weather_fn = lambda_.Function(
            self,
            "WeatherCheckFunction",
            runtime=LAMBDA_RUNTIME,
            handler="handler.handler",
            code=lambda_.Code.from_asset("lambdas/weather_check"),
            timeout=LAMBDA_TIMEOUT,
            environment={"LATITUDE": latitude, "LONGITUDE": longitude, "TIMEZONE": timezone_name},
        )

        sky_objects_fn = lambda_.Function(
            self,
            "SkyObjectsCheckFunction",
            runtime=LAMBDA_RUNTIME,
            handler="handler.handler",
            code=lambda_.Code.from_asset("lambdas/sky_objects_check"),
            timeout=LAMBDA_TIMEOUT,
            environment={
                "LATITUDE": latitude,
                "LONGITUDE": longitude,
                "TIMEZONE": timezone_name,
                "ASTRONOMY_API_SECRET_NAME": astronomy_api_secret_name,
            },
        )
        astronomy_api_secret.grant_read(sky_objects_fn)

        calendar_fn = lambda_.Function(
            self,
            "CalendarCheckFunction",
            runtime=LAMBDA_RUNTIME,
            handler="handler.handler",
            code=lambda_.Code.from_asset("lambdas/calendar_check"),
            timeout=LAMBDA_TIMEOUT,
            environment={
                "TIMEZONE": timezone_name,
                "GOOGLE_OAUTH_SECRET_NAME": google_oauth_secret_name,
                "MIN_FREE_BLOCK_MINUTES": str(min_free_block_minutes),
            },
        )
        google_oauth_secret.grant_read(calendar_fn)

        decision_fn = lambda_.Function(
            self,
            "DecisionEngineFunction",
            runtime=LAMBDA_RUNTIME,
            handler="handler.handler",
            code=lambda_.Code.from_asset("lambdas/decision_engine"),
            timeout=LAMBDA_TIMEOUT,
        )

        compose_fn = lambda_.Function(
            self,
            "ComposeMessageFunction",
            runtime=LAMBDA_RUNTIME,
            handler="handler.handler",
            code=lambda_.Code.from_asset("lambdas/compose_message"),
            timeout=LAMBDA_TIMEOUT,
        )
        compose_fn.add_to_role_policy(
            iam.PolicyStatement(
                actions=["bedrock:InvokeModel"],
                resources=[
                    f"arn:{self.partition}:bedrock:{self.region}::foundation-model/{BEDROCK_NOVA_MICRO_MODEL_ID}"
                ],
            )
        )

        weather_task = tasks.LambdaInvoke(
            self, "CheckWeather", lambda_function=weather_fn, payload_response_only=True
        )
        sky_objects_task = tasks.LambdaInvoke(
            self, "CheckSkyObjects", lambda_function=sky_objects_fn, payload_response_only=True
        )
        calendar_task = tasks.LambdaInvoke(
            self, "CheckCalendar", lambda_function=calendar_fn, payload_response_only=True
        )

        collect_signals = sfn.Parallel(
            self,
            "CollectSignals",
            result_selector={
                "weather.$": "$[0]",
                "sky.$": "$[1]",
                "calendar.$": "$[2]",
            },
        )
        collect_signals.branch(weather_task)
        collect_signals.branch(sky_objects_task)
        collect_signals.branch(calendar_task)

        decide = tasks.LambdaInvoke(self, "Decide", lambda_function=decision_fn, payload_response_only=True)

        compose = tasks.LambdaInvoke(
            self,
            "Compose",
            lambda_function=compose_fn,
            payload_response_only=True,
            result_path="$.composedMessage",
        )
        notify = tasks.SnsPublish(
            self,
            "Notify",
            topic=topic,
            message=sfn.TaskInput.from_json_path_at("$.composedMessage"),
            subject="Tonight's sky",
        )

        worth_notifying = sfn.Choice(self, "WorthNotifying")
        worth_notifying.when(sfn.Condition.boolean_equals("$.notify", True), compose.next(notify))
        worth_notifying.otherwise(sfn.Succeed(self, "NothingToReport"))

        definition = collect_signals.next(decide).next(worth_notifying)

        state_machine = sfn.StateMachine(
            self,
            "StargazingStateMachine",
            definition_body=sfn.DefinitionBody.from_chainable(definition),
            timeout=Duration.minutes(5),
        )

        scheduler_role = iam.Role(
            self, "StargazingSchedulerRole", assumed_by=iam.ServicePrincipal("scheduler.amazonaws.com")
        )
        state_machine.grant_start_execution(scheduler_role)

        scheduler.CfnSchedule(
            self,
            "DailyStargazingCheck",
            flexible_time_window=scheduler.CfnSchedule.FlexibleTimeWindowProperty(mode="OFF"),
            schedule_expression="cron(0 9 * * ? *)",
            schedule_expression_timezone=timezone_name,
            target=scheduler.CfnSchedule.TargetProperty(
                arn=state_machine.state_machine_arn,
                role_arn=scheduler_role.role_arn,
            ),
        )

        self.state_machine = state_machine
        self.topic = topic
