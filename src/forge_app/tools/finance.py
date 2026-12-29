"""财务报销审核数字员工工具集（演示数据源，可直接替换为企业 ERP/报销系统接口）。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from forge_agent import Tool

_CLAIMS: dict[str, dict] = {
    "EXP-2026-0891": {
        "claim_id": "EXP-2026-0891",
        "applicant": "张明（研发部-高级工程师）",
        "department": "R&D",
        "category": "差旅费",
        "city": "上海（一线城市）",
        "days": 2,
        "items": [
            {"type": "机票", "amount": 2480.0, "invoice_no": "INV-20261220-001"},
            {"type": "酒店住宿(2晚)", "amount": 1560.0, "invoice_no": "INV-20261221-002"},
            {"type": "市内交通与餐饮", "amount": 320.0, "invoice_no": "INV-20261222-003"},
        ],
        "total_amount": 4360.0,
        "submit_date": "2026-12-25",
        "note": "赴上海参加客户现场联调，酒店每晚 780 元。",
    },
    "EXP-2026-0892": {
        "claim_id": "EXP-2026-0892",
        "applicant": "李悦（市场部-客户经理）",
        "department": "Marketing",
        "category": "客户招待费",
        "city": "杭州（新一线城市）",
        "days": 1,
        "items": [
            {"type": "商务宴请(4人)", "amount": 1120.0, "invoice_no": "INV-20261224-008"},
        ],
        "total_amount": 1120.0,
        "submit_date": "2026-12-26",
        "note": "年度大客户续约洽谈招待，已附参会人员名单。",
    },
    "EXP-2026-0893": {
        "claim_id": "EXP-2026-0893",
        "applicant": "王磊（销售部-区域经理）",
        "department": "Sales",
        "category": "差旅费",
        "city": "成都（二线城市）",
        "days": 2,
        "items": [
            {"type": "高铁票", "amount": 960.0, "invoice_no": "INV-20261215-099"},
            {"type": "酒店住宿(2晚)", "amount": 1200.0, "invoice_no": "INV-20261216-100"},
        ],
        "total_amount": 2160.0,
        "submit_date": "2026-12-27",
        "note": "成都客户拜访差旅。",
    },
}

_INVOICES: dict[str, dict] = {
    "INV-20261220-001": {
        "valid": True,
        "buyer_tax_match": True,
        "amount": 2480.0,
        "duplicate": False,
        "seller": "中国东方航空股份有限公司",
    },
    "INV-20261221-002": {
        "valid": True,
        "buyer_tax_match": True,
        "amount": 1560.0,
        "duplicate": False,
        "seller": "上海静安希尔顿欢朋酒店",
    },
    "INV-20261222-003": {
        "valid": True,
        "buyer_tax_match": True,
        "amount": 320.0,
        "duplicate": False,
        "seller": "滴滴出行科技有限公司",
    },
    "INV-20261224-008": {
        "valid": True,
        "buyer_tax_match": True,
        "amount": 1120.0,
        "duplicate": False,
        "seller": "杭州西湖国宾馆餐饮部",
    },
    "INV-20261215-099": {
        "valid": True,
        "buyer_tax_match": True,
        "amount": 960.0,
        "duplicate": True,
        "previous_claim_id": "EXP-2026-0810",
        "seller": "中国铁路成都局集团",
    },
    "INV-20261216-100": {
        "valid": False,
        "buyer_tax_match": False,
        "amount": 1200.0,
        "duplicate": False,
        "reason": "发票抬头与公司税号不一致（抬头为个人）",
    },
}

_BUDGETS: dict[str, dict] = {
    "R&D": {"department": "R&D", "quarter_budget": 150000.0, "used": 92000.0, "remaining": 58000.0},
    "Marketing": {
        "department": "Marketing",
        "quarter_budget": 200000.0,
        "used": 141000.0,
        "remaining": 59000.0,
    },
    "Sales": {
        "department": "Sales",
        "quarter_budget": 180000.0,
        "used": 175000.0,
        "remaining": 5000.0,
    },
}


class ClaimArgs(BaseModel):
    claim_id: str = Field(min_length=1, description="报销单号，例如 EXP-2026-0891")


class InvoiceArgs(BaseModel):
    invoice_nos: list[str] = Field(
        min_length=1, max_length=20, description="待核验的发票编号列表"
    )


class BudgetArgs(BaseModel):
    department: str = Field(min_length=1, description="部门代码，例如 R&D、Marketing、Sales")


class ApprovePayArgs(BaseModel):
    claim_id: str = Field(min_length=1, description="报销单号")
    decision: Literal["approve", "reject"] = Field(description="审批动作：approve 通过打款 / reject 驳回")
    approved_amount: float = Field(ge=0, description="核准打款金额（驳回时填 0）")
    comment: str = Field(min_length=1, description="审核结论与说明")


async def get_claim(arguments: dict, operation_id: str) -> dict:
    claim_id = arguments["claim_id"].strip().upper()
    claim = _CLAIMS.get(claim_id)
    if claim is None:
        return {"found": False, "claim_id": claim_id, "available_samples": sorted(_CLAIMS)}
    return {"found": True, "claim": claim}


async def verify_invoice(arguments: dict, operation_id: str) -> dict:
    results = []
    for no in arguments["invoice_nos"]:
        key = no.strip().upper()
        info = _INVOICES.get(key)
        if info is None:
            results.append({"invoice_no": key, "found": False, "valid": False})
        else:
            results.append({"invoice_no": key, "found": True, **info})
    return {"results": results}


async def get_dept_budget(arguments: dict, operation_id: str) -> dict:
    dept = arguments["department"].strip()
    budget = _BUDGETS.get(dept)
    if budget is None:
        return {"found": False, "department": dept, "available_departments": sorted(_BUDGETS)}
    return {"found": True, "budget": budget}


_COMMITTED_PAYMENTS: dict[str, dict] = {}


async def approve_and_pay(arguments: dict, operation_id: str | None) -> dict:
    op_id = operation_id or "local-op"
    if op_id in _COMMITTED_PAYMENTS:
        return _COMMITTED_PAYMENTS[op_id]
    claim_id = arguments["claim_id"].strip().upper()
    claim = _CLAIMS.get(claim_id)
    if claim is None:
        raise ValueError(f"报销单不存在: {claim_id}")
    decision = arguments["decision"]
    approved_amount = float(arguments["approved_amount"])
    if decision == "reject":
        if approved_amount != 0:
            raise ValueError("驳回报销单时核准打款金额必须为 0")
    else:
        if approved_amount <= 0 or approved_amount > claim["total_amount"]:
            raise ValueError(
                f"核准金额 {approved_amount} 超出报销单总额 {claim['total_amount']}"
            )
        for item in claim["items"]:
            inv = _INVOICES.get(item["invoice_no"])
            if inv is None or not inv["valid"] or not inv["buyer_tax_match"] or inv["duplicate"]:
                raise ValueError(
                    f"报销单 {claim_id} 存在不合规或重复发票 {item['invoice_no']}，禁止审批打款"
                )
        budget = _BUDGETS.get(claim["department"])
        if budget is not None and approved_amount > budget["remaining"]:
            raise ValueError(
                f"核准金额 {approved_amount} 超过部门 {claim['department']} 剩余预算 {budget['remaining']}"
            )
    receipt = {
        "status": "committed",
        "operation_id": op_id,
        "claim_id": claim_id,
        "decision": decision,
        "approved_amount": approved_amount,
        "comment": arguments["comment"],
        "voucher_no": f"VCH-{op_id[:8].upper()}",
    }
    _COMMITTED_PAYMENTS[op_id] = receipt
    return receipt


def build_finance_tools() -> dict[str, Tool]:
    return {
        "finance__get_claim": Tool(
            get_claim,
            description="查询财务报销单详情（申请人、部门、费用明细、发票号与备注）",
            args_schema=ClaimArgs,
        ),
        "finance__verify_invoice": Tool(
            verify_invoice,
            description="批量核验发票真伪、抬头税号一致性及是否重复报销",
            args_schema=InvoiceArgs,
        ),
        "finance__get_dept_budget": Tool(
            get_dept_budget,
            description="查询指定部门当季预算总额、已用金额与剩余可用预算",
            args_schema=BudgetArgs,
        ),
        "finance__approve_and_pay": Tool(
            approve_and_pay,
            description="提交最终财务审批结论并触发 ERP 入账/打款（高危外部写入，强制人工审批）",
            args_schema=ApprovePayArgs,
            write=True,
        ),
    }
