#!/usr/bin/env python3
import aws_cdk as cdk

from stargazer_infra.stargazer_stack import StargazerStack

app = cdk.App()
StargazerStack(app, "StargazerStack")

app.synth()
