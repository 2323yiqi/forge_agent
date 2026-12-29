---
name: reimbursement-policy
description: 公司差旅与日常费用报销审核制度与合规红线。
version: "1.0"
requires:
  tools: [finance__get_claim, finance__verify_invoice, finance__get_dept_budget, finance__approve_and_pay]
---

# 差旅与费用报销审核 SOP

## 1. 核查步骤
1. 调用 `finance__get_claim` 获取报销单详情。
2. 并行调用 `finance__verify_invoice`（核验全部发票）和 `finance__get_dept_budget`（核查所属部门剩余预算）。
3. 按下列标准逐项比对并形成结构化审核意见。

## 2. 报销标准
- **一线城市（北上广深）住宿**：上限 `700 元/晚`；超出 20% 以内可提示财务主管特批，超出 20% 以上应建议驳回或按上限核减。
- **新一线/二线城市住宿**：上限 `500 元/晚`。
- **差旅餐饮与市内交通**：上限 `200 元/天`。
- **客户招待费**：人均不超过 `300 元`，须附参会人员名单。

## 3. 绝对红线（触碰则必须驳回）
- 任一发票验真不通过、或抬头/税号与公司不一致。
- 任一发票存在重复报销记录（`duplicate=true`）。
- 报销总金额超过所属部门当季剩余预算。

## 4. 审批与执行
- 核查完成后，调用 `finance__approve_and_pay` 提交结论（合规/小幅超标特批传 `approve`，触碰红线传 `reject` 且 `approved_amount=0`）。该工具为高危外部写入，将自动暂停并转交财务主管人工审批。
