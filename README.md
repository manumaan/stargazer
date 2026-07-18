# Stargazer

An always-on AWS agent that checks nightly conditions and proactively
notifies you when stargazing is worthwhile — clear skies, an ISS pass, a
bright planet, or an active meteor shower — but only during a free evening
block on your calendar. Silence is the default state; it should almost
never fire.

Daily EventBridge Scheduler -> Step Functions:

```
Parallel(Weather, Sky Objects, Calendar) -> Decision (rule-based)
    -> Choice: nothing notable -> stop
             : worth surfacing -> Compose (Bedrock Nova Micro) -> SNS email
```

See [`stargazer_infra/stargazer_stack.py`](stargazer_infra/stargazer_stack.py)
for the full resource wiring and
[`lambdas/decision_engine/handler.py`](lambdas/decision_engine/handler.py)
for the notification filter logic.

## Prerequisites

- Python 3.12+ locally (to match the Lambda runtime)
- Node.js 20+ and the AWS CDK Toolkit (`npm install -g aws-cdk`) — CDK's
  Python bindings run on top of Node via jsii
- An AWS account with credentials configured (`aws configure`)
- A Google Cloud project with the Calendar API enabled and an OAuth 2.0
  "Desktop app" Client ID (for the calendar free/busy check)

Every Lambda uses only the Python stdlib and `boto3` (already present in the
Lambda runtime) — no `requests`, no `google-api-python-client`. That means
no dependency bundling or Docker is required to deploy.

## Setup

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

Edit the `context` block in [`cdk.json`](cdk.json) with your own values:

| Key | Meaning |
|---|---|
| `stargazer:latitude` / `longitude` | Your location, for weather + sky-object lookups |
| `stargazer:timezone` | IANA timezone (e.g. `America/Los_Angeles`) — the scheduler uses this natively, so DST is handled automatically |
| `stargazer:notification_email` | Where the SNS topic sends the nightly notification |
| `stargazer:min_free_block_minutes` | Minimum free calendar gap to count as "available" |
| `stargazer:google_oauth_secret_name` | Secrets Manager secret name for the Calendar OAuth credentials |
| `stargazer:astronomy_api_secret_name` | Secrets Manager secret name for AstronomyAPI.com credentials (planet/moon data) |

## Deploy

```bash
cdk bootstrap   # first time only, per account/region
cdk deploy
```

This creates **placeholder** values in both secrets (`REPLACE_ME` fields) so
the stack can synthesize without real credentials baked into the CDK code.
Immediately after deploying, populate them for real:

```bash
python3 scripts/provision_google_oauth.py \
    --client-id <your-oauth-client-id> \
    --client-secret <your-oauth-client-secret>
```

This opens a browser for one-time consent and prints an
`aws secretsmanager put-secret-value` command with the refresh token —
run it as printed. The refresh token itself is never written to disk.

For AstronomyAPI.com, sign up for a free account at
[astronomyapi.com](https://astronomyapi.com) to get an Application ID and
Secret, then:

```bash
aws secretsmanager put-secret-value \
    --secret-id stargazer/astronomy-api \
    --secret-string '{"application_id":"...","application_secret":"..."}'
```

Confirm the SNS email subscription (check your inbox for a "Subscription
Confirmation" email from AWS) — notifications won't deliver until you do.

## How the pieces fit together

- **Weather** ([`lambdas/weather_check`](lambdas/weather_check/handler.py)):
  Open-Meteo, keyless. Computes tonight's dark window (sunset -> next
  sunrise) and the mean cloud cover within it.
- **Sky objects** ([`lambdas/sky_objects_check`](lambdas/sky_objects_check/handler.py)):
  [Pollux Labs' ISS Pass API](https://iss-api.polluxlabs.io/) (keyless, real
  SGP4/TLE propagation, filters to naked-eye-visible passes) for the ISS
  signal, and [AstronomyAPI.com](https://astronomyapi.com)'s
  `/v2/bodies/positions` endpoint (Basic Auth, credentials in Secrets
  Manager) for planets and Moon phase/illumination. Both replace an earlier
  attempt at Open Notify + VisiblePlanets.dev, which turned out to be
  dead/unreachable. Each call degrades to `null` independently on failure
  rather than failing the whole Lambda.
- **Calendar** ([`lambdas/calendar_check`](lambdas/calendar_check/handler.py)):
  scans a configurable evening window (default 19:00–02:00 local, via
  `EVENING_WINDOW_START`/`EVENING_WINDOW_END` env vars) for the largest free
  gap, since it runs in parallel with Weather and doesn't know the precise
  dark window. Decision Lambda checks the two overlap before treating it as
  a real "free tonight" signal.
- **Decision** ([`lambdas/decision_engine`](lambdas/decision_engine/handler.py)):
  pure rule-based filter, no AI, no network calls. Meteor shower peak dates
  are a hardcoded constant table
  ([`meteor_showers.py`](lambdas/decision_engine/meteor_showers.py)) since
  they drift by only a day or two year to year.
- **Compose** ([`lambdas/compose_message`](lambdas/compose_message/handler.py)):
  the only AI step — Bedrock Nova Micro turns the structured payload into a
  short plain-text message. Falls back to a canned string on any failure so
  a Bedrock hiccup never silently swallows a real notification.
- **Notify**: a direct Step Functions -> SNS integration (no Lambda needed
  for a single `sns:Publish` call).

## Testing

```bash
python3 -m pytest tests/ -v
```

31 unit tests cover each Lambda handler (mocking external HTTP calls and AWS
clients — no real network/AWS access needed) plus CDK assertions on the
synthesized stack (resource shape, IAM scoping). Beyond unit tests, this has
also been deployed and run end-to-end against real external APIs during
development — the `iss_pass`, `planets`, and `moon` fields have all been
confirmed to return real, non-null data from a live run.

## Known gaps / things to revisit

- **Bedrock Nova Micro pricing** — reverify current per-token pricing at
  deploy time (model ID `amazon.nova-micro-v1:0` is confirmed).
- **CloudWatch log retention** isn't explicitly configured — Lambda's
  default (un-managed, no expiry) log groups are used to avoid pulling in a
  custom-resource dependency for a personal-scale project. Add explicit
  `logs.LogGroup` + retention if that matters to you.
