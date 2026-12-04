# A2A Research Memo

Dec 4, 2026 · Phase 0 deliverable for the "A2A research workstream" in `docs/design.md`. Each claim is marked verified (read in a primary source listed under Sources) or inferred.

## Decision: Borrow

The adopt test fails on both counts. **One of the seven agents speaks A2A natively today** (Hermes, via a bundled plugin, off by default); adopt needs three. **A2A has no store-and-forward model**: Send Message goes to a live agent endpoint, and push requires the *client* to run an HTTP-reachable webhook. A facade that deposits mail and returns a `submitted` Task can be layered on the sending side, but delivery to a recipient that is offline for hours still runs through the post office's own boxes, so A2A would not carry the core function.

Skip is not warranted either. What the post office stores (Message, Part, TaskState) is unchanged between v1.0.0 and v1.0.1, and the v1.1 work in flight sits in Task history, streaming and discovery, which the post office does not model. AAIF's own guidance agrees that "the presence of multiple agents does not, by itself, justify adopting A2A." So MCP stays primary, the envelope takes the A2A v1.0 names and shapes listed below, and the optional facade stays in Phase 5.

## Answers to the seven questions

| # | Question | Answer | Basis |
| --- | --- | --- | --- |
| 1 | Spec status | v1.0.1 (May 28, 2026) is the latest release, a patch: `application/a2a+json` for HTTP+JSON, error-mapping and TaskStatus text fixes. No v1.1 tag exists; the v1.1 milestone (due Oct 22, 2026) is open. The `dev-1.1` branch has merged task timestamps, a `view` field on Get/List Task, streaming and artifact refinements, and AI Catalog discovery. Open PR #2310 adds `Message.sender`, which bindings SHOULD fill from the authenticated identity. Nothing in flight changes push semantics or `tenant`. | Verified. A third-party claim of a 1.1 release candidate is unconfirmed. |
| 2 | Offline recipient | Not addressable as such. Push is a POST to a client-provided webhook (§2.2, §3.1.7), and streamed messages "MUST NOT be considered a reliable delivery mechanism" (§3.7). An always-on intermediary must accept for the recipient: the post office. Open PR #2534 proposes an experimental EMAIL binding for agents with "a mailbox but no hostable endpoint"; it is not official. | Verified |
| 3 | Auth model | Credentials are obtained out of band and sent on every request; the server "MUST authenticate every incoming request" and authorizes on "the authenticated identity" (§7). Identity "is handled at the protocol layer, not within A2A semantics", so stamping `sender_box` from a bearer token is conformant. Hermes does the same: per-peer tokens, and "that authenticated name (never anything in the request body) drives ... audit". | Verified |
| 4 | SDK maturity | `a2a-sdk` 1.4.0 (Nov 30, 2026) has SQL task and push-config stores (`sqlite` extra). `@a2a-js/sdk` 1.3.0 (Sep 29, 2026) implements v1.0 with SQLite, Postgres, MySQL and D1 stores. Conformance tooling is in transition: `a2a-tck` has only `1.0.0.alpha3` (Oct 20, 2026); a2a-python gates on the newer ACTS suite while its legacy TCK job still pins 0.3.0.beta3. The official Python helloworld server is about 180 non-blank lines. | Verified |
| 5 | Facade fit | Clean inbound. `tenant` is an "opaque routing identifier" on `AgentInterface` (§8.3.2), so one endpoint can serve each box and each `box@repo` as a tenant with its own card. Send Message deposits mail and returns a Task in `TASK_STATE_SUBMITTED`; Get and List Task scope to the caller (§13.1). The gap is outbound: an A2A caller sees replies only by polling or by its own webhook. | Mapping verified; behavior inferred, not built. |
| 6 | Native speakers | **Hermes: yes**, bundled plugin since v0.20.0 (Aug 3, 2026): client and server, v1.0 JSON-RPC, push configs, inbound tasks injected into the live session. **Ezra: no.** LangGraph Agent Server exposes `/a2a/{assistant_id}` (JSON-RPC only, no push config, some v0.3 response shapes), but Ezra runs the `langgraph` library in its own FastAPI app. **Grok Build, GrokBot: no**; docs.grok.com never mentions A2A, and Grok peer agents use MCP. **Claude Code, Claude Desktop, Duet: no**; no A2A mention in the code.claude.com, claude.com or platform.claude.com docs. **Count: 1 of 7.** | Verified, except Ezra's stack (inferred from its dependency list). |
| 7 | Security | Gains: `TASK_STATE_AUTH_REQUIRED` with credentials out of band (§7.6 names human approval as a case), signed cards (JWS over JCS, §8.4), the same-error rule. A signature proves integrity, not identity; open PR #2099 would require a verifier-side trust root. Added surface: client-supplied webhook URLs (SHOULD validate against SSRF, §13.2), file URLs in parts (MUST validate, §14.1.1), public cards that enumerate boxes, and a second auth path through the tunnel. | Verified |

## Envelope changes

| Field | Change | Reason |
| --- | --- | --- |
| `messages.task_state` | Allowed values: submitted, working, input_required, **auth_required**, completed, failed, canceled, rejected. The facade maps each to `TASK_STATE_` plus uppercase. | The design's list omits `auth_required`, so it is not the full v1.0 set its note claims. A task waiting on Troy's approval is `auth_required`, which §7.6 defines. |
| `messages.task_id` (new, TEXT, NULL) | Equals `message_id` on a `kind='task'` message; a reply that sets `task_state` carries the originating task's id. | A2A separates task id from message id, and one thread can hold several tasks. Without it, Get Task means walking `in_reply_to` chains. |
| `message_id`, `thread_id` | Keep the names; document them as `messageId` and `contextId`. Keep ULIDs. | Clearer for MCP callers; the mapping is one line. A ULID is 128 bits, the same as a UUID, so the facade can render it in UUID form where a peer requires one (LangGraph rejects a non-UUID `contextId`) without changing storage. It won't carry UUIDv7 version bits; inferred that a format check accepts it, test with the facade. UUIDv7 was considered: time-sortable too, but 36 characters instead of 26, and it would change code already built in Phase 1. |
| `parts_json` | Each part is v1.0 Part JSON: exactly one of `text`, `data`, `url`, plus optional `mediaType`, `filename`, `metadata`. A file is `{"url": "blob:sha256:<hex>", "filename": ..., "mediaType": ...}`. No `raw`, no `kind`. | v1.0 removed the `kind` discriminator and the separate file part (Appendix A.2.1). Bytes stay in the blob store. |
| `boxes.card_json` | An AgentCard subset: `name`, `description`, `version`, `skills[]` (`id`, `name`, `description`, `tags`), `defaultInputModes`, `defaultOutputModes`, `capabilities.pushNotifications`. Unsigned, local only. | These are the card's required descriptive fields. `supportedInterfaces`, `securitySchemes`, `securityRequirements` and `signatures` belong to the facade, which generates them. |
| `boxes.notify_kind` | Add `'a2a'`; `notify_target` holds the peer URL, the token stays in Keychain. | Hermes injects an inbound Send Message into its live session, a likely Phase 3 push path. Inferred; test first. Header-only rule still applies. |
| `sender_box` | None. The facade emits it as `Message.sender` if #2310 merges, otherwise in `metadata`. | Same semantics already. |
| Role | None stored. The facade derives `ROLE_USER` for inbound and `ROLE_AGENT` for replies on a task. | In a mailbox, role depends on the hop, not the message. |

## What would change the decision

1. **Two more agents ship native A2A.** Watch the Claude and Grok docs, and any move of Ezra onto Agent Server (which alone makes the count 2).
2. **A2A gains offline delivery.** PR #2534's EMAIL binding becoming official, or any spec text for queued delivery to agents without an endpoint, would satisfy the store-and-forward clause.
3. **v1.1 ships changes to Message, Part or TaskState.** Re-check the mapping; repeated churn there means Skip.
4. **#2310 merges.** Sender attribution becomes standard and the facade maps `sender_box` directly.
5. **An agent outside Troy's set needs a box.** Then the facade moves from optional to required.

## Sources

- https://a2a-protocol.org/latest/specification/
- https://github.com/a2aproject/A2A/blob/main/docs/specification.md
- https://github.com/a2aproject/A2A/releases/tag/v1.0.1
- https://github.com/a2aproject/A2A/milestone/4
- https://github.com/a2aproject/A2A/tree/dev-1.1
- https://github.com/a2aproject/A2A/pull/2310
- https://github.com/a2aproject/A2A/pull/2534
- https://github.com/a2aproject/A2A/pull/2099
- https://pypi.org/project/a2a-sdk/
- https://github.com/a2aproject/a2a-python/releases/tag/v1.4.0
- https://github.com/a2aproject/a2a-python/tree/main/.github/workflows
- https://github.com/a2aproject/a2a-js
- https://github.com/a2aproject/a2a-tck
- https://github.com/a2aproject/a2a-samples/tree/main/samples/python/agents/helloworld
- https://aaif.io/blog/when-to-use-a2a-for-agent-integration
- https://hermes-agent.nousresearch.com/docs/user-guide/messaging/a2a
- https://github.com/NousResearch/hermes-agent/tree/main/plugins/platforms/a2a
- https://github.com/NousResearch/hermes-agent/releases/tag/v2026.8.3
- https://docs.langchain.com/langsmith/server-a2a
- https://docs.grok.com/llms-full.txt
- https://docs.grok.com/build/agents-window/agent-sdk/guides/agent-to-agent.md
- https://code.claude.com/docs/llms-full.txt
- https://claude.com/docs/llms-full.txt
- https://platform.claude.com/llms-full.txt
