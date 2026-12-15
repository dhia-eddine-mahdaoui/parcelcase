# Adapter contract

Use one trusted store per deployment. All incoming requests must provide an Authorization header with a Bearer token equal to INGRESS_TOKEN. The adapter is responsible for checking upstream signatures or credentials, resolving identity and removing unnecessary personal information. Never accept a verification flag supplied by a shopper.

## Sources

- POST /ingress/gorgias takes the [ticket context](https://developers.gorgias.com/reference/the-tickethttpintegration-object) and [message](https://developers.gorgias.com/reference/the-ticketmessage-object) as an explicit projection. The merchant adapter adds order_id and verified after identity checks. Only incoming messages are accepted. The ticket ID and message ID serve different purposes. Each message ID can appear once.
- POST /ingress/order takes a merchant order snapshot. Bind the helpdesk customer to the store’s normalized customer ID before sending. Prices are integer cents in CAD or USD. The order must refer to a single shipment before the automated comparison can proceed.
- POST /ingress/easypost accepts an [EasyPost event](https://docs.easypost.com/docs/events) with description tracker.updated and a [Tracker result](https://docs.easypost.com/docs/trackers). The order’s tracker ID and tracking code must both match. The application orders scans by their timestamps. All timestamps must include offsets and are stored in UTC.

See [a synthetic three-source example](../examples/projections.json). Submit each top-level value to its corresponding endpoint. The captured timestamps are historical. Use a new set of IDs or an empty database when replaying fixtures. The Pydantic models in casework/contracts.py define the accepted subset. No endpoint accepts provider credentials or raw signed webhooks directly.

## Decision rules

Unverified customers receive a neutral identity request. Multiple shipments require manual matching. Existing replacements or refunds stop repeat remedies. An order worth 300 or more in its own currency goes to a lead. The delivery grace period is 24 elapsed hours and the in-transit monitoring window is 72 hours. These are illustrative store policies, not carrier commitments. A due time is a suggested deadline and does not start a background job.

The latest source timestamp wins regardless of arrival order. A repeat with the same event key and normalized body returns duplicate. Conflicting reuses and ambiguous equal timestamps return 409. Malformed projections return 422. A newer event or a clock-driven policy change invalidates a pending approval. SQLite serializes approvals and a unique shipment key prevents two prepared traces across different tickets. The prototype keeps one trace per shipment permanently. Reopening requires a new design for trace closure.

The decision export contains the [Gorgias internal-note fields](https://developers.gorgias.com/docs/create-a-new-message-in-ticket-via-api) and an intentionally invalid placeholder sender. A production adapter would need to map an authenticated agent to a valid sender, authorize the destination, and reconcile retries with remote state. This app never posts the prepared note.

## Deployment limits

Only use synthetic records on a trusted machine. Sessions use a shared operator identity and local passwords. Before any real pilot, add named SSO roles, TLS, per-merchant isolation, signed ingestion with replay windows, a retention schedule, encryption and deletion controls, upstream monitoring, backups and a tested recovery path. The current inbox recomputes cases on request and is intended for small queues.
