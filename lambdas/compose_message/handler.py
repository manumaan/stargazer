"""Compose Lambda: turns the Decision Lambda's structured payload into a
short plain-text notification via Bedrock Nova Micro. Never allowed to block
the notification from sending -- any failure falls back to a canned message.
"""

import json

import boto3

MODEL_ID = "amazon.nova-micro-v1:0"
MAX_TOKENS = 150
TEMPERATURE = 0.4
FALLBACK_MESSAGE = "Clear skies tonight — check conditions for details."

SYSTEM_PROMPT = (
    "You are composing a short stargazing notification. You will receive "
    "tonight's qualifying sky events as JSON. Rank them: an ISS pass > an "
    "active meteor shower within 3 days of peak > a planet with magnitude "
    "below -1.5 > other planets. Lead with the highest-ranked event. Mention "
    "moon illumination only if it materially affects visibility (e.g. bright "
    "moon washing out a meteor shower). Keep the message under 60 words, "
    "plain text, no markdown. Include exact times and compass directions."
)

_bedrock_client = boto3.client("bedrock-runtime")


def handler(event, context):
    try:
        response = _bedrock_client.converse(
            modelId=MODEL_ID,
            system=[{"text": SYSTEM_PROMPT}],
            messages=[{"role": "user", "content": [{"text": json.dumps(event)}]}],
            inferenceConfig={"maxTokens": MAX_TOKENS, "temperature": TEMPERATURE},
        )
        return response["output"]["message"]["content"][0]["text"]
    except Exception:
        return FALLBACK_MESSAGE
