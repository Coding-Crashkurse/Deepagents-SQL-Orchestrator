from __future__ import annotations

from typing import Any, Callable

import json

from langchain.agents.middleware import wrap_tool_call
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, ToolMessage
from langchain_core.tools import BaseTool
from langgraph.graph.state import CompiledStateGraph

from deepagents.graph import create_deep_agent
from sql_subagent_prompts import SQL_AUDITOR_SYSTEM_PROMPT, SQL_AUTHOR_SYSTEM_PROMPT


def _extract_latest_schema_payload(messages: list) -> dict[str, Any] | None:
    for message in reversed(messages):
        if isinstance(message, ToolMessage) and message.name == "get_schema":
            try:
                if isinstance(message.content, str):
                    return json.loads(message.content)
                if isinstance(message.content, dict):
                    return message.content
            except Exception:
                return None
    return None


def _extract_latest_user_question(messages: list) -> str:
    for message in reversed(messages):
        if isinstance(message, HumanMessage):
            return message.content if isinstance(message.content, str) else str(message.content)
    return ""


def _simplify_schema(payload: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    tables = payload.get("tables", {})
    simplified: dict[str, list[dict[str, Any]]] = {}
    for table_name, columns in tables.items():
        if not isinstance(columns, list):
            continue
        simplified[table_name] = [
            {"name": col.get("name"), "type": col.get("type")}
            for col in columns
            if isinstance(col, dict)
        ]
    return simplified


@wrap_tool_call(name="SubagentHandoff")
def _log_and_enrich_subagent_handoff(request, handler):
    tool_call = request.tool_call or {}
    if tool_call.get("name") != "task":
        return handler(request)

    args = dict(tool_call.get("args") or {})
    subagent_type = args.get("subagent_type", "unknown")
    description = args.get("description", "")
    state_messages = request.state.get("messages", []) if isinstance(request.state, dict) else []

    payload = _extract_latest_schema_payload(state_messages)
    user_question = _extract_latest_user_question(state_messages)

    parts = []
    if user_question:
        parts.append(f"USER_QUESTION: {user_question}")
    parts.append(f"TASK: {description or '<empty>'}")

    if payload:
        parts.append("DIALECT: sqlite")
        parts.append(
            "SCHEMA: "
            + json.dumps(_simplify_schema(payload), ensure_ascii=False, sort_keys=True)
        )
        parts.append(
            "CONSTRAINTS: "
            + json.dumps(payload.get("constraints", {}), ensure_ascii=False, sort_keys=True)
        )
        parts.append(
            "BUSINESS_GLOSSARY: "
            + json.dumps(payload.get("business_glossary", {}), ensure_ascii=False, sort_keys=True)
        )

    enriched_description = "\n\n".join(parts)
    args["description"] = enriched_description

    print(f"[handoff] subagent={subagent_type}")
    print("[handoff] description:")
    print(enriched_description)

    new_tool_call = dict(tool_call)
    new_tool_call["args"] = args
    return handler(request.override(tool_call=new_tool_call))


def create_sql_agent(
    *,
    model: str | BaseChatModel | None = None,
    get_schema_tool: BaseTool | Callable | dict[str, Any],
    execute_sql_tool: BaseTool | Callable | dict[str, Any],
    system_prompt: str,
    interrupt_on_execute_sql: bool = False,
    debug: bool = False,
    name: str = "sql-orchestrator",
) -> CompiledStateGraph:
    subagents = [
        {
            "name": "sql_author",
            "description": "Write parameterized SQLite SELECT queries from user intent.",
            "system_prompt": SQL_AUTHOR_SYSTEM_PROMPT,
            "tools": [],
        },
        {
            "name": "sql_auditor",
            "description": "Review SQL for correctness, safety, and policy compliance.",
            "system_prompt": SQL_AUDITOR_SYSTEM_PROMPT,
            "tools": [],
        },
    ]

    interrupt_on = {"execute_sql": True} if interrupt_on_execute_sql else None
    tools = [get_schema_tool, execute_sql_tool]

    return create_deep_agent(
        model=model,
        tools=tools,
        system_prompt=system_prompt,
        subagents=subagents,
        interrupt_on=interrupt_on,
        middleware=[_log_and_enrich_subagent_handoff],
        general_purpose_agent=False,
        enable_prompt_caching=False,
        debug=debug,
        name=name,
    )
