"""人力资源招聘协作 MCP Server（可通过 stdio 启动，亦可替换为企业 ATS/日历 HTTP MCP 服务）。"""

from __future__ import annotations

from typing import Any, Literal

from mcp.server.fastmcp import Context, FastMCP

from forge_app.tools.hr import (
    check_talent_pool,
    find_free_slots,
    get_resume,
    send_interview_invite,
    tag_candidate,
)

server = FastMCP("hr")


def _op_id(ctx: Context) -> str | None:
    meta = ctx.request_context.meta
    if meta is None:
        return None
    dumped = meta.model_dump()
    val = dumped.get("forge/operation_id")
    return str(val) if val else None


@server.tool(name="get_resume")
async def mcp_get_resume(candidate_id: str) -> dict[str, Any]:
    """获取候选人简历详情、期望薪资、技能栈与投递渠道。"""
    return await get_resume({"candidate_id": candidate_id}, None)


@server.tool(name="check_talent_pool")
async def mcp_check_talent_pool(candidate_id: str) -> dict[str, Any]:
    """查询人才库历史面评记录及是否处于 6 个月重复投递冷却期。"""
    return await check_talent_pool({"candidate_id": candidate_id}, None)


@server.tool(name="find_free_slots")
async def mcp_find_free_slots(role: str) -> dict[str, Any]:
    """查询对应招聘岗位面试官未来 3 个工作日的空闲面试时段。"""
    return await find_free_slots({"role": role}, None)


@server.tool(name="tag_candidate")
async def mcp_tag_candidate(
    candidate_id: str,
    grade: Literal["A", "B", "C"],
    summary: str,
) -> dict[str, Any]:
    """为候选人写入内部初筛评级（A/B/C）与评语（低危内部写入，免审批）。"""
    return await tag_candidate(
        {"candidate_id": candidate_id, "grade": grade, "summary": summary},
        None,
    )


@server.tool(name="send_interview_invite")
async def mcp_send_interview_invite(
    candidate_id: str,
    slot: str,
    message: str,
    ctx: Context,
) -> dict[str, Any]:
    """向候选人发送正式面试邀约并锁定面试官日历（对外不可逆写入，强制人工审批）。"""
    return await send_interview_invite(
        {"candidate_id": candidate_id, "slot": slot, "message": message},
        _op_id(ctx),
    )


if __name__ == "__main__":
    server.run(transport="stdio")
