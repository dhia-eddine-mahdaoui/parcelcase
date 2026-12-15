# Parcelcase

A support agent opens a missing delivery ticket and sees the customer’s message, the matching order, the latest carrier scans and a proposed next step in one place. The agent can check the evidence, prepare a carrier investigation or refer the case to a lead. Every approval produces a downloadable decision record.

[![A support agent reviews a disputed delivery and prepares a local trace record](docs/media/parcelcase.gif)](docs/media/parcelcase.mp4)

[Watch the 16-second film with sound · 1080p](docs/media/parcelcase.mp4)

![A disputed delivery with carrier evidence and proposed reply](docs/workspace.png)

## Try the cases

Open ticket **4821**. Canada Post recorded delivery, but the customer says the parcel never arrived. The workspace identifies a disputed delivery, explains why the grace period has elapsed and drafts a response without promising a refund. Review the four scans and enter a note before preparing the trace. Download the JSON record to see the exact facts and proposed helpdesk note.

Compare it with ticket **4826**. The account has not been verified, so the workspace withholds the order and carrier details. [Mobile verification view](docs/verification.png)

The included store and conversations are fictional. This is an independent, single-store integration sandbox. The application has no outbound helpdesk, shipping or payment client. Approval saves an internal note and task locally. No email, refund, reshipment or carrier claim is sent.

## Local setup

Run in a fresh checkout with Docker Compose and OpenSSL.

```sh
umask 077
test ! -e .env && (
  for key in SESSION_KEY INGRESS_TOKEN AGENT_PASSWORD; do
    printf '%s=%s\n' "$key" "$(openssl rand -hex 24)"
  done
) > .env
docker compose build
docker compose run --rm web python -m casework.sample
docker compose up -d --wait
grep '^AGENT_PASSWORD=' .env
```

Open http://127.0.0.1:8963 and use the password value. Seeding skips any database with existing events. The private SQLite volume survives container restarts. The examples use the current clock, so monitoring windows eventually expire.

## Integration boundary

An authenticated adapter sends JSON to three endpoints. Read [the integration guide](docs/contracts.md) for the field mapping, replay behaviour and what needs to change before live use.

The classifier compares the incoming text with labelled examples using TF-IDF weighted word and phrase vectors and cosine similarity. Ambiguous, weak or non-shipping matches go to an operator. The classifier’s similarity is not a calibrated probability. Policy chooses an allowed response from reviewed templates and inserts the verified facts. The model cannot grant compensation. The eight example tickets cover delivery disputes, stalled shipments, recent scans, high-value orders, delivery exceptions, identity checks, damaged goods and previous refunds.

## Read-only MCP

On a trusted host with access to this deployment, launch the standard input/output server with the following command.

```sh
docker compose exec -T web python -m casework.mcp
```

The tool `investigate_shipment` accepts a numeric ticket identifier. Ask an assistant to compare 4821 and 4826. It receives the decision, suggested reply and source count. Raw customer text and tracking numbers stay outside the tool response. Docker access is administrative. Do not give a general-purpose shell to store staff for this connection.

## Tests

Use Python 3.12 with uv. The test suite runs on temporary databases and includes stale approvals, a simultaneous eight-way replay, source ordering, route boundaries, session checks and MCP restrictions.

```sh
uv sync --locked --all-extras
uv run --all-extras pytest -q
```

The local classifier and policy examples are deliberately small. The tests establish expected behaviour on synthetic cases. Evaluate a larger, consented and redacted corpus before choosing operational thresholds.

Manrope is distributed under the [SIL Open Font License](casework/static/OFL.txt).
