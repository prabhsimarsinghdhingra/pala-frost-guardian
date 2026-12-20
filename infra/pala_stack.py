"""Pala infrastructure (AWS CDK v2, Python).

UNTESTED: written without network access, so it has not been synthesized. Run
`cdk synth` first and fix any API-name drift for your installed aws-cdk-lib.

Flow:
  EventBridge schedule (18:00 and 06:00 IST) -> assess Lambda (all fields)
  assess Lambda -> DynamoDB audit row; if RED -> start Step Functions workflow
  Workflow: notify (pauses on task token) -> if no ack in time -> escalate -> if still none, mark unacknowledged
  Ack link (API Gateway -> ack Lambda) resumes the workflow with SendTaskSuccess.
"""
import os

from aws_cdk import CfnOutput, Duration, RemovalPolicy, Stack
from aws_cdk import aws_apigatewayv2 as apigw
from aws_cdk import aws_apigatewayv2_integrations as integ
from aws_cdk import aws_dynamodb as ddb
from aws_cdk import aws_events as events
from aws_cdk import aws_events_targets as targets
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as _lambda
from aws_cdk import aws_sns as sns
from aws_cdk import aws_sns_subscriptions as subs
from aws_cdk import aws_stepfunctions as sfn
from aws_cdk import aws_stepfunctions_tasks as tasks
from constructs import Construct

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class PalaStack(Stack):
    def __init__(self, scope: Construct, cid: str, alert_email: str,
                 ack_timeout_min: int = 15, **kw):
        super().__init__(scope, cid, **kw)

        # ---- Data -------------------------------------------------------
        fields = ddb.Table(self, "Fields",
            partition_key=ddb.Attribute(name="field_id", type=ddb.AttributeType.STRING),
            billing_mode=ddb.BillingMode.PAY_PER_REQUEST, removal_policy=RemovalPolicy.DESTROY)
        assessments = ddb.Table(self, "Assessments",   # audit trail of every prediction
            partition_key=ddb.Attribute(name="field_id", type=ddb.AttributeType.STRING),
            sort_key=ddb.Attribute(name="ts", type=ddb.AttributeType.STRING),
            billing_mode=ddb.BillingMode.PAY_PER_REQUEST, time_to_live_attribute="ttl",
            stream=ddb.StreamViewType.NEW_AND_OLD_IMAGES, removal_policy=RemovalPolicy.DESTROY)
        outcomes = ddb.Table(self, "Outcomes",          # what actually happened each morning (owner-reported)
            partition_key=ddb.Attribute(name="field_id", type=ddb.AttributeType.STRING),
            sort_key=ddb.Attribute(name="night", type=ddb.AttributeType.STRING),
            billing_mode=ddb.BillingMode.PAY_PER_REQUEST, removal_policy=RemovalPolicy.DESTROY)
        alerts = ddb.Table(self, "Alerts",             # task tokens, keyed by alert id
            partition_key=ddb.Attribute(name="alert_id", type=ddb.AttributeType.STRING),
            billing_mode=ddb.BillingMode.PAY_PER_REQUEST, time_to_live_attribute="ttl",
            removal_policy=RemovalPolicy.DESTROY)

        topic = sns.Topic(self, "Alerts-Topic", display_name="Pala frost alerts")
        topic.add_subscription(subs.EmailSubscription(alert_email))

        # ---- Lambdas (all share one code asset) ---------------------------
        code = _lambda.Code.from_asset(ROOT, exclude=[
            "cdk.out", "infra", "tests", ".git", ".venv", "*.md", "app.py", "cdk.json", "run_local.py",
            "pala-data.json", "requirements-cdk.txt", "__pycache__"])

        def fn(name: str, handler: str, timeout: int = 30, mem: int = 256, env=None):
            return _lambda.Function(self, name, runtime=_lambda.Runtime.PYTHON_3_12,
                handler=handler, code=code, timeout=Duration.seconds(timeout),
                memory_size=mem, environment=env or {})

        notify_fn = fn("NotifyFn", "pala.handlers.notify_handler",
                       env={"ALERTS_TABLE": alerts.table_name, "TOPIC_ARN": topic.topic_arn,
                            "FIELDS_TABLE": fields.table_name})
        alerts.grant_read_write_data(notify_fn)
        fields.grant_read_data(notify_fn)               # looks up the farmer / backup contact names
        topic.grant_publish(notify_fn)

        # ---- Alert workflow (task tokens) ---------------------------------
        def notify_step(sid: str, stage: str) -> tasks.LambdaInvoke:
            return tasks.LambdaInvoke(self, sid, lambda_function=notify_fn,
                integration_pattern=sfn.IntegrationPattern.WAIT_FOR_TASK_TOKEN,
                task_timeout=sfn.Timeout.duration(Duration.minutes(ack_timeout_min)),
                payload=sfn.TaskInput.from_object({
                    "token": sfn.JsonPath.task_token,
                    "field_id": sfn.JsonPath.string_at("$.field_id"),
                    "summary": sfn.JsonPath.string_at("$.summary"),
                    "stage": stage}),
                result_path="$.ack_" + stage)

        primary = notify_step("NotifyFarmer", "primary")
        escalate = notify_step("EscalateToContact", "escalation")
        acked = sfn.Succeed(self, "Acknowledged")
        unacked = sfn.Fail(self, "UnacknowledgedAlert",
            cause="No acknowledgement after escalation", error="NoAck")

        primary.add_catch(escalate, errors=["States.Timeout"], result_path="$.timeout_primary")
        primary.next(acked)
        escalate.add_catch(unacked, errors=["States.Timeout"], result_path="$.timeout_escalation")
        escalate.next(acked)

        machine = sfn.StateMachine(self, "AlertWorkflow",
            definition_body=sfn.DefinitionBody.from_chainable(primary),
            timeout=Duration.hours(3))

        # ---- Assess Lambda + schedules ------------------------------------
        assess_env = {"FIELDS_TABLE": fields.table_name,
                      "ASSESSMENTS_TABLE": assessments.table_name,
                      "STATE_MACHINE_ARN": machine.state_machine_arn}
        assess_fn = fn("AssessFn", "pala.handlers.assess_handler", timeout=60, env=assess_env)
        assess_api_fn = fn("AssessApiFn", "pala.handlers.assess_api_handler", timeout=60, env=assess_env)
        for f in (assess_fn, assess_api_fn):
            fields.grant_read_data(f)
            assessments.grant_write_data(f)
            machine.grant_start_execution(f)
        fields.grant_read_data(assess_fn)

        # 18:00 IST = 12:30 UTC (evening check), 06:00 IST = 00:30 UTC (morning check)
        for rid, hour in (("EveningCheck", "12"), ("MorningCheck", "0")):
            events.Rule(self, rid, schedule=events.Schedule.cron(minute="30", hour=hour),
                        targets=[targets.LambdaFunction(assess_fn)])

        # ---- HTTP API: acknowledge link + on-demand assess ----------------
        ack_fn = fn("AckFn", "pala.handlers.ack_handler", env={"ALERTS_TABLE": alerts.table_name})
        alerts.grant_read_data(ack_fn)
        # SendTaskSuccess does not support resource-level scoping, hence "*".
        ack_fn.add_to_role_policy(iam.PolicyStatement(
            actions=["states:SendTaskSuccess"], resources=["*"]))

        api = apigw.HttpApi(self, "Api")
        api.add_routes(path="/ack/{alert_id}", methods=[apigw.HttpMethod.GET],
                       integration=integ.HttpLambdaIntegration("AckInt", ack_fn))
        api.add_routes(path="/assess/{field_id}", methods=[apigw.HttpMethod.GET],
                       integration=integ.HttpLambdaIntegration("AssessInt", assess_api_fn))
        fields_api_fn = fn("FieldsApiFn", "pala.handlers.fields_handler",
                           env={"FIELDS_TABLE": fields.table_name})
        fields.grant_read_write_data(fields_api_fn)
        for cid, method, path in (("FieldsListInt", apigw.HttpMethod.GET, "/fields"),
                                  ("FieldsCreateInt", apigw.HttpMethod.POST, "/fields"),
                                  ("FieldsShareInt", apigw.HttpMethod.POST, "/fields/{field_id}/share")):
            api.add_routes(path=path, methods=[method],
                           integration=integ.HttpLambdaIntegration(cid, fields_api_fn))
        hist_env = {"FIELDS_TABLE": fields.table_name, "ASSESSMENTS_TABLE": assessments.table_name,
                    "OUTCOMES_TABLE": outcomes.table_name}
        history_fn = fn("HistoryFn", "pala.handlers.history_handler", env=hist_env)
        outcomes_fn = fn("OutcomesFn", "pala.handlers.outcomes_handler", env=hist_env)
        for f in (history_fn, outcomes_fn):
            fields.grant_read_data(f)
            assessments.grant_read_data(f)
        outcomes.grant_read_data(history_fn)
        outcomes.grant_read_write_data(outcomes_fn)
        api.add_routes(path="/history/{field_id}", methods=[apigw.HttpMethod.GET],
                       integration=integ.HttpLambdaIntegration("HistoryInt", history_fn))
        api.add_routes(path="/outcomes", methods=[apigw.HttpMethod.POST],
                       integration=integ.HttpLambdaIntegration("OutcomesInt", outcomes_fn))
        web_fn = fn("WebFn", "pala.handlers.web_handler")
        scen_fn = fn("ScenariosFn", "pala.handlers.scenarios_handler")
        api.add_routes(path="/", methods=[apigw.HttpMethod.GET],
                       integration=integ.HttpLambdaIntegration("WebInt", web_fn))
        api.add_routes(path="/scenarios", methods=[apigw.HttpMethod.GET],
                       integration=integ.HttpLambdaIntegration("ScenInt", scen_fn))
        notify_fn.add_environment("ACK_BASE_URL", api.api_endpoint)

        CfnOutput(self, "ApiUrl", value=api.api_endpoint)
        CfnOutput(self, "FieldsTable", value=fields.table_name)
        CfnOutput(self, "StateMachineArn", value=machine.state_machine_arn)
