"""人力资源招聘数字员工工具集（演示数据源，可直接替换为企业 ATS/日历/邮件接口）。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from forge_agent import Tool

_RESUMES: dict[str, dict] = {
    "CAND-2026-3041": {
        "candidate_id": "CAND-2026-3041",
        "name": "陈思远",
        "role": "高级后端工程师",
        "years_exp": 6,
        "education": "本科 · 计算机科学与技术（985）",
        "expected_salary_k": 38,
        "skills": ["Python", "Go", "PostgreSQL", "Kafka", "Redis", "分布式事务"],
        "highlights": "主导过日均 500 万笔支付清算系统的架构重构，具备高并发与金融对账落地经验。",
        "channel": "员工内推",
    },
    "CAND-2026-3042": {
        "candidate_id": "CAND-2026-3042",
        "name": "林嘉豪",
        "role": "高级后端工程师",
        "years_exp": 4,
        "education": "硕士 · 软件工程",
        "expected_salary_k": 52,
        "skills": ["Java", "Spring Cloud", "MySQL", "Redis"],
        "highlights": "负责过电商订单中台开发，期望薪资高于当前岗位带宽（30k-42k）。",
        "channel": "猎头推荐",
    },
    "CAND-2026-3043": {
        "candidate_id": "CAND-2026-3043",
        "name": "周浩",
        "role": "高级后端工程师",
        "years_exp": 5,
        "education": "本科 · 信息管理",
        "expected_salary_k": 32,
        "skills": ["Python", "Django", "MySQL"],
        "highlights": "主要负责内部后台管理系统维护，无高并发或分布式系统经验。",
        "channel": "招聘网站直投",
    },
}

_TALENT_POOL: dict[str, dict] = {
    "CAND-2026-3041": {"in_pool": False, "in_cooldown": False, "history": []},
    "CAND-2026-3042": {"in_pool": False, "in_cooldown": False, "history": []},
    "CAND-2026-3043": {
        "in_pool": True,
        "in_cooldown": True,
        "last_interview_date": "2026-10-12",
        "last_result": "一面未通过（系统设计深度不足）",
        "cooldown_until": "2027-04-12",
    },
}

_INTERVIEWER_SLOTS: dict[str, list[str]] = {
    "高级后端工程师": [
        "2026-12-29 14:00-15:00（面试官：研发负责人-刘洋）",
        "2026-12-30 10:30-11:30（面试官：研发负责人-刘洋）",
        "2026-12-30 16:00-17:00（面试官：架构师-赵敏）",
    ],
}

_TAGS: dict[str, dict] = {}


class CandidateArgs(BaseModel):
    candidate_id: str = Field(min_length=1, description="候选人编号，例如 CAND-2026-3041")


class SlotsArgs(BaseModel):
    role: str = Field(min_length=1, description="招聘岗位名称，例如 高级后端工程师")


class TagArgs(BaseModel):
    candidate_id: str = Field(min_length=1, description="候选人编号")
    grade: Literal["A", "B", "C"] = Field(description="初筛评级：A 推荐面试 / B 待定 / C 不匹配")
    summary: str = Field(min_length=1, description="简明初筛评语")


class InviteArgs(BaseModel):
    candidate_id: str = Field(min_length=1, description="候选人编号")
    slot: str = Field(min_length=1, description="选定的面试时间与面试官")
    message: str = Field(min_length=1, description="发送给候选人的面试邀约正文")


async def get_resume(arguments: dict, operation_id: str) -> dict:
    cid = arguments["candidate_id"].strip().upper()
    resume = _RESUMES.get(cid)
    if resume is None:
        return {"found": False, "candidate_id": cid, "available_samples": sorted(_RESUMES)}
    return {"found": True, "resume": resume}


async def check_talent_pool(arguments: dict, operation_id: str) -> dict:
    cid = arguments["candidate_id"].strip().upper()
    record = _TALENT_POOL.get(cid, {"in_pool": False, "in_cooldown": False, "history": []})
    return {"candidate_id": cid, **record}


_SENT_INVITES: dict[str, dict] = {}


async def find_free_slots(arguments: dict, operation_id: str | None) -> dict:
    role = arguments["role"].strip()
    slots = _INTERVIEWER_SLOTS.get(role)
    if slots is None:
        return {
            "found": False,
            "role": role,
            "slots": [],
            "available_roles": sorted(_INTERVIEWER_SLOTS),
        }
    return {"found": True, "role": role, "slots": slots}


async def tag_candidate(arguments: dict, operation_id: str | None) -> dict:
    cid = arguments["candidate_id"].strip().upper()
    _TAGS[cid] = {"grade": arguments["grade"], "summary": arguments["summary"]}
    return {"saved": True, "candidate_id": cid, **_TAGS[cid]}


async def send_interview_invite(arguments: dict, operation_id: str | None) -> dict:
    op_id = operation_id or "local-op"
    if op_id in _SENT_INVITES:
        return _SENT_INVITES[op_id]
    cid = arguments["candidate_id"].strip().upper()
    if cid not in _RESUMES:
        raise ValueError(f"候选人不存在: {cid}")
    pool = _TALENT_POOL.get(cid)
    if pool and pool.get("in_cooldown"):
        raise ValueError(
            f"候选人 {cid} 处于冷却期（至 {pool.get('cooldown_until')}），禁止发送面试邀约"
        )
    receipt = {
        "sent": True,
        "operation_id": op_id,
        "candidate_id": cid,
        "slot": arguments["slot"],
        "calendar_event_id": f"CAL-{op_id[:8].upper()}",
    }
    _SENT_INVITES[op_id] = receipt
    return receipt


def build_hr_tools() -> dict[str, Tool]:
    return {
        "hr__get_resume": Tool(
            get_resume,
            description="获取候选人简历详情、期望薪资、技能栈与投递渠道",
            args_schema=CandidateArgs,
        ),
        "hr__check_talent_pool": Tool(
            check_talent_pool,
            description="查询人才库历史面评记录及是否处于 6 个月重复投递冷却期",
            args_schema=CandidateArgs,
        ),
        "hr__find_free_slots": Tool(
            find_free_slots,
            description="查询对应招聘岗位面试官未来 3 个工作日的空闲面试时段",
            args_schema=SlotsArgs,
        ),
        "hr__tag_candidate": Tool(
            tag_candidate,
            description="为候选人写入内部初筛评级（A/B/C）与评语（低危内部写入，免审批）",
            args_schema=TagArgs,
        ),
        "hr__send_interview_invite": Tool(
            send_interview_invite,
            description="向候选人发送正式面试邀约并锁定面试官日历（对外不可逆写入，强制人工审批）",
            args_schema=InviteArgs,
            write=True,
        ),
    }
