# Crossvet in T3 Code (MCP)

**Status: untested in T3.** The entry below follows T3 Code's `docs/user/tools.md` at upstream `a154aa7`. It was not run in T3 because T3 was not installed on the build machine. The same `crossvet mcp` server was checked over MCP stdio: `decide_claim` returned the same JSON as `crossvet claim --json` for all seven example packets.

Add Crossvet to `~/.t3/userdata/settings.json`:

```json
{"mcpServers": {"crossvet": {"command": "crossvet", "args": ["mcp"]}}}
```

- `decide_claim` (is a search claim worth a page change?) needs no key and calls no model.
- Tools that call a model, such as `ask_model` and `review_diff`, need that vendor's key in the server's environment. Add `"env": {"GOOGLE_API_KEY": "${GOOGLE_API_KEY}"}` to pass a reference, never the value. On macOS, T3 may already read the variables from your login shell.
- Two different models are involved. The **T3 chat model** is the one you talk to in T3. The **Crossvet task model** is the one Crossvet calls (`explain_route` says which), and the answer names it. Record both when you compare runs.

To check it in T3, ask a thread to call `crossvet` `decide_claim` with the contents of `docs/examples/claim-decisions/broad-saturday-claim.json`. Expected: `"decision": "review_claim"`, `"reason": "claim_broader_than_passage"`.
