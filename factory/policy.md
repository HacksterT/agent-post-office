# Factory policy

This repository's own rules for the software factory's agents. The shared
factory files are replaced on every upgrade; this file never is. Keep each
section to a few lines: every agent that reads it pays for it.

## Project

Agent Post Office: one store-and-forward mailbox, served as an MCP server
(Python, official MCP SDK / FastMCP) on the owner's Mac mini, so each of the
owner's agents can send to and read from its own box wherever it runs. The
design and build brief is `docs/design.md`. Accept only work that serves it,
and REJECT what its non-goals exclude (orchestration, scheduled polling,
multi-user, agent-comms migration). Build in its phase order: work for a
phase whose predecessor's gate hasn't passed is NEEDS-INFO.

## Approval

Experimental, low-risk repository: lean hard toward APPROVE. Approve what
works and meets the spec, even when it isn't how you would have written it.
Notes don't block; the parker turns real ones into follow-ups. Small related
extras the reviewers passed are fine.

Escalate only when an acceptance criterion isn't met or can't be confirmed, or
the change:

- could put a secret, credential or personal data into this public repository;
- changes `docs/design.md` or licensing and attribution (`LICENSE`,
  `LICENSES/`, `NOTICE.md`);
- deploys anything, or writes to a real external service when it merges.
- changes authentication, sender identity, box isolation or
  `allowed_recipients` enforcement, token storage, or the access proxy's
  allowlist and tiers. A bug there breaks the post office's trust model
  silently, so a human reads every such change.

Everything else in the default list (new dependencies, CI config, schema
changes, spec Assumptions you'd have made differently) you approve, and say
so under Why.

## Code

None. `AGENTS.md` covers this project's code conventions.

## Security

Mail is an injection channel and the server holds credentials; these are the
hot spots (`docs/design.md`, Auth and identity, Security):

- Sender identity: `sender_box` comes only from the caller's credential. Any
  path where input can set or influence it is a blocker.
- Box isolation: reads, acks and file fetches only for the caller's own box;
  `allowed_recipients` enforced on send.
- Tokens: stored only as hashes; never logged, echoed or committed. Admin and
  approval operations never exposed over MCP.
- Message content is untrusted data: nothing executes it; `send` and
  `put_file` reject secret patterns; push carries headers, never bodies.
- Proxy read-only access: allowlist, deny list and tiers enforced in code;
  approvals happen outside MCP.
- Tunnel: only the MCP path is exposed; admin, approval and health stay local.
- The audit log is append-only.
- The repository is public: no secrets, personal data, private hostnames or
  internal URLs in code, fixtures, logs or docs.

## UI

The post office window (`postoffice window`) is the one browser surface:
an owner-only page on loopback, served from `src/postoffice/window/`
(`index.html`, `window.css`, `window.js`). It is a brass-and-wood post office
counter: one column per box, envelopes for deliveries, a letter modal, a
compose modal, and the admin page for repos, boxes and tokens. The other
surfaces are MCP tools and the admin CLI.

- Look: the CSS variables in `window.css` (`--wood`, `--brass`, `--paper`,
  `--ink`, `--stamp-red`) and its serif `--font`. New UI reuses them; no new
  palette, fonts or frameworks.
- Code: plain HTML, CSS and JavaScript, no build step and no dependencies.
  Content from the store or from agents is set with `textContent`, never
  `innerHTML`. The CSP (`default-src 'none'; script-src 'self'; style-src
  'self'`) is not loosened: no inline scripts or styles.
- Behavior: every control is reachable and usable by keyboard, modals trap
  and return focus, errors from the API are shown as text near the control,
  destructive actions (deactivating a box, revoking a token) ask to confirm,
  and the narrow-screen and reduced-motion rules in `window.css` keep working.

## Users

Agents, each with its own box and credential: Claude Code (one box per repo),
Claude Desktop, Duet (cloud, through the tunnel), Hermes, Ezra, GrokBot and
Grok Build. The owner uses the admin CLI and notifications.
