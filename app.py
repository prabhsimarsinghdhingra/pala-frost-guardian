import os

import aws_cdk as cdk

from infra.pala_stack import PalaStack

app = cdk.App()
PalaStack(
    app, "PalaStack",
    alert_email=app.node.try_get_context("alert_email") or "you@example.com",
    ack_timeout_min=int(app.node.try_get_context("ack_timeout_min") or 15),
    env=cdk.Environment(account=os.getenv("CDK_DEFAULT_ACCOUNT"),
                        region=os.getenv("CDK_DEFAULT_REGION", "ap-south-1")),
)
app.synth()
