---
name: jd-screening-rubric
description: 技术与通用岗位简历初筛评分标准、薪资带宽与约面规范。
version: "1.0"
requires:
  tools: [hr__get_resume, hr__check_talent_pool, hr__find_free_slots, hr__tag_candidate, hr__send_interview_invite]
---

# 简历初筛与约面 SOP

## 1. 核查步骤
1. 并行调用 `hr__get_resume` 与 `hr__check_talent_pool`，获取候选人简历及历史面评/冷却期状态。
2. 对照岗位要求完成 A/B/C 分级，先调用 `hr__tag_candidate` 写入内部评级与评语。
3. 若评为 A 类，调用 `hr__find_free_slots` 查询面试官档期，再调用 `hr__send_interview_invite` 发起面试邀约（将自动暂停等待 HRBP / 用人经理审批）。

## 2. 高级后端工程师评分标准
- **技术匹配（核心）**：5 年以上后端经验，熟练掌握 Python/Go/Java 之一，具备高并发、分布式系统或金融/支付对账经验优先。
- **薪资带宽**：`30k - 42k/月`；超过 42k 需标注「薪资超带宽」，一般评为 B 类由用人经理评估是否特批。
- **冷却期红线**：若 `in_cooldown=true`（半年内面试未通过），直接评为 C 类，不得发起面试邀约。

## 3. 分级定义
- **A 类（推荐面试）**：核心能力强匹配、薪资在带宽内、无冷却期冲突 → 查档期并发起邀约审批。
- **B 类（待定/需沟通）**：能力达标但薪资超带宽或部分条件欠缺 → 打 B 标签，不自动发邀约，输出建议给 HRBP。
- **C 类（不匹配）**：经验差距大或处于冷却期 → 打 C 标签，不发邀约，说明淘汰原因。
