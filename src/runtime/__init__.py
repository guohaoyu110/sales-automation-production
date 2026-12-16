"""Agent runtime: the Agent_Subgraph, its model client, tool allowlists and limits, degrade templates,
output validation, and the technician and customer-analysis entry points.

Tool execution is injected as a callable (ToolInvoker). tool_invoker.InProcessToolBackend runs the
8 tools in this process. LocalBackend and MCPBackend (task 7.2) will use the same call signature.
"""
