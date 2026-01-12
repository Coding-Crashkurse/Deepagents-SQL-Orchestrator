from __future__ import annotations

import argparse
import json
import os
import sys
import threading
from typing import Any

from dotenv import load_dotenv
from langchain_core.messages import HumanMessage
from langchain_core.tools import StructuredTool

from demo_sqlite_db import safe_execute_sqlite, schema_summary, setup_demo_db
from sql_agent import create_sql_agent
from sql_subagent_prompts import (
    MAIN_SYSTEM_PROMPT_TEMPLATE,
)


def main() -> int:
    load_dotenv(dotenv_path=".env")

    parser = argparse.ArgumentParser(description="Deepagent SQL demo with 2 subagents.")
    parser.add_argument(
        "--question",
        "-q",
        default=None,
        help="User question for the agent to answer.",
    )
    parser.add_argument(
        "--db-path",
        default="demo.db",
        help="SQLite database path for the demo.",
    )
    parser.add_argument(
        "--no-agent",
        action="store_true",
        help="Skip the LLM agent and run a direct SQL demo.",
    )
    args = parser.parse_args()

    constraints = {
        "dialect": "sqlite",
        "allowed_tables": ["customers", "orders", "order_items", "products"],
        "disallowed_columns": ["customers.email", "email"],
        "default_limit": 50,
        "hard_limit": 200,
        "timeout_seconds": 2.0,
    }
    business_glossary = {
        "paid_order": "orders.status = 'paid'",
        "revenue_cents": "sum(order_items.quantity * order_items.unit_price_cents)",
    }
    conn = setup_demo_db(args.db_path, check_same_thread=False)
    db_lock = threading.Lock()

    def get_schema() -> dict[str, Any]:
        with db_lock:
            tables = schema_summary(conn)
        return {
            "dialect": "sqlite",
            "tables": tables,
            "constraints": constraints,
            "business_glossary": business_glossary,
        }

    def execute_sql(
        sql: str,
        params: dict[str, Any] | None = None,
        hard_limit: int | None = None,
    ) -> dict[str, Any]:
        limit_value = constraints["hard_limit"]
        if hard_limit is not None:
            limit_value = min(int(hard_limit), int(constraints["hard_limit"]))
        with db_lock:
            cols, rows = safe_execute_sqlite(
                conn,
                sql,
                params=params or {},
                hard_limit=limit_value,
                timeout_seconds=constraints["timeout_seconds"],
                allowed_tables=constraints["allowed_tables"],
                disallowed_columns=constraints["disallowed_columns"],
            )
        return {"columns": cols, "rows": rows, "row_count": len(rows)}

    get_schema_tool = StructuredTool.from_function(
        func=get_schema,
        name="get_schema",
        description="Return SQLite schema summary, constraints, and glossary.",
    )
    execute_sql_tool = StructuredTool.from_function(
        func=execute_sql,
        name="execute_sql",
        description="Execute a read-only SQLite query with safety checks.",
    )

    model_name = "openai:gpt-4o-mini"

    if args.no_agent:
        sample_sql = """
        SELECT
            o.customer_id,
            COUNT(*) AS paid_orders
        FROM orders o
        WHERE o.status = :status
        GROUP BY o.customer_id
        ORDER BY paid_orders DESC
        """
        _, rows = safe_execute_sqlite(
            conn,
            sample_sql,
            params={"status": "paid"},
            hard_limit=constraints["hard_limit"],
            timeout_seconds=constraints["timeout_seconds"],
            allowed_tables=constraints["allowed_tables"],
            disallowed_columns=constraints["disallowed_columns"],
        )
        for row in rows:
            print(row)
        return 0

    if not os.getenv("OPENAI_API_KEY"):
        print("[main] openai model selected but OPENAI_API_KEY is not set.")
        return 1
    try:
        import langchain_openai  # noqa: F401
    except Exception:
        print("[main] openai model selected but langchain_openai is not installed.")
        print("[main] Install with: uv add langchain-openai")
        return 1

    main_prompt = MAIN_SYSTEM_PROMPT_TEMPLATE.format(
        constraints_json=json.dumps(constraints, indent=2, sort_keys=True)
    )

    agent = create_sql_agent(
        model=model_name,
        get_schema_tool=get_schema_tool,
        execute_sql_tool=execute_sql_tool,
        system_prompt=main_prompt,
        interrupt_on_execute_sql=False,
        debug=False,
    )

    question = (
        args.question
        or "How many paid orders per customer since 2025-06-01?"
    )
    result = agent.invoke({"messages": [HumanMessage(content=question)]})
    final_message = result["messages"][-1]
    print(final_message.content)
    return 0


if __name__ == "__main__":
    sys.exit(main())
