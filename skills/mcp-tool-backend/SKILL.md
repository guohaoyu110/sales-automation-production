---
name: mcp-tool-backend
description: Use when exposing a set of business tools through an MCP server, or when adding a switch between local tool calls and MCP calls. Use it for the server schema, the client session lifecycle, timeouts, and the equivalence test between backends. Do not use it for a single in-process function call with no second backend.
---

# Expose tools over MCP behind a backend switch

## When to use

- The same tools must run both in-process and through an MCP server.
- Several clients need the same tools.

## Inputs you need before starting

- The tool input models (Pydantic) and their outputs.
- The MCP SDK version pinned in requirements.

## Steps

1. Generate each tool's name, description, and input schema from its Pydantic input model. Do not write schema by hand. Add a test that compares the MCP tool list with the model.
2. Build the server with the lowlevel server API when the schema must match the Pydantic model exactly. The high-level helper builds the schema from function signatures and may differ.
3. Validate arguments in one place. Return the same result object for local and MCP calls, so the caller does not know the backend.
4. Default to stdio for a local run. Offer streamable HTTP for shared use. Validate both transports in a test.
5. The client keeps one long-lived session. The MCP SDK is async, so run its event loop in a dedicated thread if the caller is synchronous.
6. On a transport failure, end the connection and reconnect on the next call. On a timeout, return an error result and keep the session.
7. Pass only the environment variables the server needs to the child process. Do not pass the whole environment.
8. Add a test that counts calls per tool, and fails if a workflow node bypasses the backend. Finding a bypass is the most important result of this check.

## Verification checklist

- [ ] The server lists exactly the expected tool names.
- [ ] Each tool's schema equals its Pydantic model.
- [ ] The local and MCP results are equal for one call in each tool family.
- [ ] Invalid arguments return an error result, not an exception.
- [ ] After close, no server process is left running (check with ps).
- [ ] Tests pass with warnings as errors. Deprecation warnings from the SDK count as failures, so use the non-deprecated client function.

## Pitfalls seen in practice

- The high-level server helper generated schemas that differed from the Pydantic models. The lowlevel API fixed it.
- A workflow node imported the tool function directly and never called the backend, so every MCP test passed while the node bypassed MCP. A call-count test caught it.
- The SDK's deprecated HTTP client raised a warning, which failed the suite under warnings-as-errors.
- A dead server URL took several seconds to fail, because of the SDK's own reconnect logic. Set the call timeout with that in mind.

## Evidence

- Tasks 7.1 to 7.4 in the production-readiness spec.

## Customer-specific parts

- The transport the customer's infrastructure allows.
- Authentication for the server (not implemented yet in this project).

## Last reviewed

- Written from the phase-2 project. Review when the MCP SDK version changes.
