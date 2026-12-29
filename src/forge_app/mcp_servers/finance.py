"""财务报销审核 MCP Server（可通过 stdio 启动，亦可替换为企业真实 HTTP MCP 服务）。"""

from __future__ import annotations

from typing import Any, Literal

from mcp.server.fastmcp import Context, FastMCP

from forge_app.tools.finance import (
    approve_and_pay,
    get_claim,
    get_dept_budget,
    verify_invoice,
)

server = FastMCP("finance")


def _op_id(ctx: Context) -> str | None:
    meta = ctx.request_context.meta
    if meta is None:
        return None
    dumped = meta.model_dump()
    val = dumped.get("forge/operation_id")
    return str(val) if val else None


@server.tool(name="get_claim")
async def mcp_get_claim(claim_id: str) -> dict[str, Any]:
    """查询财务报销单详情（申请人、部门、费用明细、发票号与备注）。"""
    return await get_claim({"claim_id": claim_id}, None)


@server.tool(name="verify_invoice")
async def mcp_verify_invoice(invoice_nos: list[str]) -> dict[str, Any]:
    """批量核验发票真伪、抬头税号一致性及是否重复报销。"""
    return await verify_invoice({"invoice_nos": invoice_nos}, None)


@server.tool(name="get_dept_budget")
async def mcp_get_dept_budget(department: str) -> dict[str, Any]:
    """查询指定部门当季预算总额、已用金额与剩余可用预算。"""
    return await get_dept_budget({"department": department}, None)


@server.tool(name="approve_and_pay")
async def mcp_approve_and_pay(
    claim_id: str,
    decision: Literal["approve", "reject"],
    approved_amount: float,
    comment: str,
    ctx: Context,
) -> dict[str, Any]:
    """提交最终财务审批结论并触发 ERP 入账/打款（高危外部写入，强制人工审批）。"""
    return await approve_and_pay(
        {
            "claim_id": claim_id,
            "decision": decision,
            "approved_amount": approved_amount,
            "comment": comment,
        },
        _op_id(ctx),
    )


if __name__ == "__main__":
    server.run(transport="stdio")
