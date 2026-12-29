import { useEffect, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { createParser } from "eventsource-parser";
import {
  ArrowLeft,
  ArrowUpRight,
  Check,
  ChevronRight,
  Copy,
  CornerDownRight,
  Pencil,
  Play,
  Plus,
  Power,
  RotateCcw,
  Search,
  Square,
  Trash2,
  X,
} from "lucide-react";
import {
  api,
  date,
  enc,
  duration,
  fmt,
  go,
  money,
  response,
  useApp,
  useData,
  useOp,
  type Activity,
  type AgentConfig,
  type AgentOptions,
  type Log,
  type Run,
  type Task,
  type Trace,
  type Usage,
} from "./api";
import {
  Button,
  Code,
  Empty,
  Heading,
  IconButton,
  Modal,
  Pager,
  Role,
  Select,
  Status,
  statuses,
} from "./ui";
import { ActivityTable } from "./overview";

export function Tasks() {
  const { wid, agents, newTask } = useApp();
  const [query, text] = useState(""),
    [status, setStatus] = useState(""),
    [role, setRole] = useState(""),
    [page, set] = useState(0),
    [roots, change] = useState(true);
  const path =
    "activity?workspace_id=" +
    enc(wid) +
    "&roots=" +
    roots +
    "&query=" +
    enc(query) +
    "&limit=16&offset=" +
    page * 15 +
    (status ? "&status=" + status : "") +
    (role ? "&agent=" + enc(role) : "");
  const q = useData<Activity[]>(path, 5000);
  return (
    <>
      <Heading title="任务中心">
        <Button variant="primary" onClick={() => newTask()}>
          <Plus />
          新建任务
        </Button>
      </Heading>
      <section className="panel">
        <div className="toolbar">
          <div className="search-field">
            <Search size={16} />
            <input
              placeholder="搜索任务或 ID"
              value={query}
              onChange={(e) => {
                set(0);
                text(e.target.value);
              }}
            />
          </div>
          <Select
            label="筛选 Agent"
            value={role}
            onChange={(e) => {
              set(0);
              setRole(e.target.value);
            }}
          >
            <option value="">全部 Agent</option>
            {agents.map((a) => (
              <option key={a.name}>{a.name}</option>
            ))}
          </Select>
          <Select
            label="任务状态"
            value={status}
            onChange={(e) => {
              set(0);
              setStatus(e.target.value);
            }}
          >
            <option value="">全部状态</option>
            {["created", "active", "succeeded", "failed", "cancelled"].map(
              (k) => (
                <option key={k} value={k}>
                  {statuses[k]}
                </option>
              ),
            )}
          </Select>
          <label className="row gap-2 muted">
            <input
              type="checkbox"
              checked={!roots}
              onChange={() => {
                set(0);
                change(!roots);
              }}
            />
            包含子任务
          </label>
        </div>
        {q.data?.length ? (
          <ActivityTable rows={q.data.slice(0, 15)} />
        ) : (
          <Empty loading={q.isLoading} error={q.error}>
            未找到任务
          </Empty>
        )}
        <Pager page={page} set={set} more={(q.data?.length ?? 0) > 15} />
      </section>
    </>
  );
}
export type AgentFormPreset = {
  description?: string;
  instructions?: string;
  tools?: string[];
  skills?: string[];
};

export function AgentFormModal({
  options,
  editName,
  preset,
  close,
  onSaved,
}: {
  options: AgentOptions;
  editName?: string;
  preset?: AgentFormPreset;
  close: () => void;
  onSaved?: (name: string) => void;
}) {
  const isEdit = Boolean(editName);
  const { act, busy } = useOp();
  const existing = useData<AgentConfig>(
    editName ? "agents/" + enc(editName) + "/config" : "",
    0,
    Boolean(editName),
  );
  const [initialized, setInitialized] = useState(!isEdit);
  const [name, setName] = useState(editName || "");
  const [description, setDescription] = useState(preset?.description || "");
  const [instructions, setInstructions] = useState(preset?.instructions || "");
  const [modelName, setModelName] = useState(
    options.default_model || options.models[0] || "",
  );
  const [temperature, setTemperature] = useState("0.3");
  const [selectedTools, setSelectedTools] = useState<string[]>(
    preset?.tools ? [...preset.tools] : [],
  );
  const [selectedSkills, setSelectedSkills] = useState<string[]>(
    preset?.skills ? [...preset.skills] : [],
  );

  useEffect(() => {
    if (isEdit && existing.data && !initialized) {
      setName(existing.data.name);
      setDescription(existing.data.description);
      setInstructions(existing.data.instructions);
      setModelName(existing.data.model_name || options.default_model || "");
      setTemperature(
        existing.data.temperature !== null
          ? String(existing.data.temperature)
          : "",
      );
      setSelectedTools(existing.data.tools);
      setSelectedSkills(existing.data.skills);
      setInitialized(true);
    }
  }, [isEdit, existing.data, initialized, options.default_model]);

  const toggle = (
    list: string[],
    setList: (v: string[]) => void,
    item: string,
  ) =>
    setList(
      list.includes(item) ? list.filter((x) => x !== item) : [...list, item],
    );

  const skillMeta = new Map(
    (options.skill_details ?? []).map((s) => [s.name, s]),
  );
  const availableToolSet = new Set(options.tools.map((t) => t.name));

  const toggleSkill = (skillName: string) => {
    if (selectedSkills.includes(skillName)) {
      setSelectedSkills(selectedSkills.filter((x) => x !== skillName));
      return;
    }
    setSelectedSkills([...selectedSkills, skillName]);
    const req = skillMeta.get(skillName)?.requires_tools ?? [];
    if (req.length) {
      const additions = req.filter(
        (t) => availableToolSet.has(t) && !selectedTools.includes(t),
      );
      if (additions.length) {
        setSelectedTools([...selectedTools, ...additions]);
      }
    }
  };

  const toolGroup = (source?: string) => {
    if (source && source.startsWith("mcp:")) {
      const server = source.split(":")[1] || "mcp";
      return "MCP · " + server;
    }
    return "内置工具";
  };

  const groupedTools = options.tools.reduce<Record<string, typeof options.tools>>(
    (acc, t) => {
      const g = toolGroup(t.source);
      (acc[g] ||= []).push(t);
      return acc;
    },
    {},
  );

  const validName = /^[a-zA-Z0-9_-]{1,64}$/.test(name.trim());
  const canSubmit =
    initialized && validName && instructions.trim().length > 0 && !busy;

  return (
    <Modal
      wide
      title={isEdit ? "编辑数字员工 · " + editName : "新建数字员工"}
      close={close}
    >
      {isEdit && !initialized ? (
        <p className="muted">正在加载角色配置...</p>
      ) : (
        <div className="stack gap-3">
          {!isEdit && (
            <label className="stack gap-1">
              <span className="tiny">
                角色标识（仅字母、数字、下划线、连字符）
              </span>
              <input
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="例如 finance_reviewer 或 hr_recruiter"
              />
            </label>
          )}
          <label className="stack gap-1">
            <span className="tiny">角色描述</span>
            <input
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="例如 财务报销初审数字员工"
            />
          </label>
          <div className="row gap-3">
            <label className="stack gap-1 flex-1">
              <span className="tiny">
                模型（共用后端 {options.default_provider || "openai"} 凭据）
              </span>
              <input
                list="forge-model-choices"
                value={modelName}
                onChange={(e) => setModelName(e.target.value)}
                placeholder="例如 deepseek-chat"
              />
              <datalist id="forge-model-choices">
                {options.models.map((m) => (
                  <option key={m} value={m} />
                ))}
              </datalist>
            </label>
            <label className="stack gap-1 w-28">
              <span className="tiny">温度 (0~2)</span>
              <input
                type="number"
                min="0"
                max="2"
                step="0.1"
                value={temperature}
                onChange={(e) => setTemperature(e.target.value)}
              />
            </label>
          </div>
          <label className="stack gap-1">
            <span className="tiny">岗位职责与系统指令 (instructions.md)</span>
            <textarea
              rows={6}
              value={instructions}
              onChange={(e) => setInstructions(e.target.value)}
              placeholder="描述该数字员工的职责边界、核查步骤、输出格式与注意事项..."
            />
          </label>
          {options.skills.length > 0 && (
            <div className="stack gap-1">
              <span className="tiny">
                挂载岗位技能 (Skills · 勾选后自动补选依赖工具)
              </span>
              <div className="stack gap-1.5 max-h-36 overflow-y-auto panel pad">
                {options.skills.map((s) => {
                  const detail = skillMeta.get(s);
                  return (
                    <label className="row gap-2 cursor-pointer" key={s}>
                      <input
                        type="checkbox"
                        checked={selectedSkills.includes(s)}
                        onChange={() => toggleSkill(s)}
                      />
                      <code>{s}</code>
                      {detail?.description && (
                        <span className="muted tiny truncate">
                          {detail.description}
                        </span>
                      )}
                    </label>
                  );
                })}
              </div>
            </div>
          )}
          {options.tools.length > 0 && (
            <div className="stack gap-1">
              <span className="tiny">
                允许调用的工具（已选 {selectedTools.length} 项）
              </span>
              <div className="stack gap-2.5 max-h-48 overflow-y-auto panel pad">
                {Object.entries(groupedTools).map(([group, list]) => (
                  <div className="stack gap-1" key={group}>
                    <span className="tiny font-medium">{group}</span>
                    {list.map((t) => (
                      <label className="row gap-2 cursor-pointer" key={t.name}>
                        <input
                          type="checkbox"
                          checked={selectedTools.includes(t.name)}
                          onChange={() =>
                            toggle(selectedTools, setSelectedTools, t.name)
                          }
                        />
                        <code>{t.name}</code>
                        {(t.write || t.requires_approval) && (
                          <span className="badge badge-warn">需审批</span>
                        )}
                        <span className="muted tiny truncate">
                          {t.description}
                        </span>
                      </label>
                    ))}
                  </div>
                ))}
              </div>
            </div>
          )}
          <div className="actions pt-2">
            <Button onClick={close}>取消</Button>
            <Button
              variant="primary"
              disabled={!canSubmit}
              onClick={() =>
                act(async () => {
                  const parsedTemp = Number.parseFloat(temperature);
                  const payload = {
                    description: description.trim(),
                    instructions: instructions.trim(),
                    model_name: modelName.trim() || null,
                    temperature: Number.isNaN(parsedTemp) ? null : parsedTemp,
                    tools: selectedTools,
                    skills: selectedSkills,
                  };
                  const savedName = isEdit && editName ? editName : name.trim();
                  if (isEdit && editName) {
                    await api("agents/" + enc(editName), "PUT", payload);
                  } else {
                    await api("agents", "POST", {
                      name: savedName,
                      ...payload,
                    });
                  }
                  onSaved?.(savedName);
                  close();
                })
              }
            >
              {isEdit ? "保存修改" : "创建并启用"}
            </Button>
          </div>
        </div>
      )}
    </Modal>
  );
}

export function Agents({ id }: { id: string }) {
  const { agents, newTask } = useApp();
  const [change, set] = useState("");
  const [creating, setCreating] = useState(false);
  const [editing, setEditing] = useState("");
  const [deleting, setDeleting] = useState("");
  const { act, busy } = useOp();
  const options = useData<AgentOptions>("agent-options").data;
  const selected = agents.find((a) => a.name === change);
  return (
    <>
      <Heading title="Agent 管理">
        <span className="muted">
          {agents.length} 个角色 · {agents.filter((a) => a.can_start).length}{" "}
          个可用入口
        </span>
        <Button size="sm" onClick={() => go("marketplace")}>
          能力市场
        </Button>
        {options?.enabled && (
          <Button
            size="sm"
            variant="primary"
            onClick={() => setCreating(true)}
          >
            <Plus />
            新建数字员工
          </Button>
        )}
      </Heading>
      <div className="cards">
        {agents
          .filter((a) => !id || enc(a.name) === id)
          .map((a) => (
            <article className="panel pad flex flex-col gap-5" key={a.name}>
              <div className="row gap-3">
                <Role name={a.name} large />
                <div className="min-w-0">
                  <h2 className="truncate">{a.name}</h2>
                  <p className="tiny">
                    v{a.version} · {a.model || "Python 回调"}
                  </p>
                </div>
                <span className="spacer" />
                <span className={"status " + (a.can_start ? "succeeded" : "")}>
                  <i />
                  {a.can_start ? "已启用" : a.entrypoint ? "已暂停" : "仅委派"}
                </span>
              </div>
              <p className="muted">{a.description || "未设置角色描述"}</p>
              <div className="row gap-2 flex-wrap">
                <span className="muted">工具</span>
                {a.tools.length
                  ? a.tools.map((t) => <code key={t}>{t}</code>)
                  : "—"}
              </div>
              <div className="actions mt-auto">
                {options?.enabled && a.provider && (
                  <>
                    <Button size="sm" onClick={() => setEditing(a.name)}>
                      <Pencil />
                      编辑
                    </Button>
                    <Button size="sm" onClick={() => setDeleting(a.name)}>
                      <Trash2 />
                      删除
                    </Button>
                  </>
                )}
                {a.entrypoint && (
                  <Button size="sm" onClick={() => set(a.name)}>
                    <Power />
                    {a.can_start ? "暂停入口" : "恢复入口"}
                  </Button>
                )}
                {a.can_start && (
                  <Button
                    size="sm"
                    variant="primary"
                    onClick={() => newTask(a.name)}
                  >
                    <Play />
                    新建任务
                  </Button>
                )}
              </div>
            </article>
          ))}
      </div>
      {id && (
        <button className="muted" onClick={() => go("agents")}>
          查看全部 Agent
        </button>
      )}
      {selected && (
        <Modal
          title={(selected.can_start ? "暂停" : "恢复") + " " + selected.name}
          close={() => set("")}
        >
          <p className="muted">
            {selected.can_start
              ? "所有工作空间将停止接受该入口的新任务和重跑。已有运行及内部委派会继续。"
              : "所有工作空间将可再次从该入口创建和运行任务。"}
          </p>
          <div className="actions pt-4">
            <Button onClick={() => set("")}>取消</Button>
            <Button
              variant="primary"
              disabled={busy}
              onClick={() =>
                act(async () => {
                  await api("agents/" + enc(change) + "/availability", "PUT", {
                    enabled: !selected.can_start,
                  });
                  set("");
                })
              }
            >
              确认
            </Button>
          </div>
        </Modal>
      )}
      {creating && options?.enabled && (
        <AgentFormModal options={options} close={() => setCreating(false)} />
      )}
      {editing && options?.enabled && (
        <AgentFormModal
          options={options}
          editName={editing}
          close={() => setEditing("")}
        />
      )}
      {deleting && (
        <Modal title={"删除数字员工 · " + deleting} close={() => setDeleting("")}>
          <p className="muted">
            将永久移除角色 <code>{deleting}</code>{" "}
            的配置目录（历史运行记录仍保留）。若该角色存在进行中或待审批任务，需先处理完成后再删除。
          </p>
          <div className="actions pt-4">
            <Button onClick={() => setDeleting("")}>取消</Button>
            <Button
              variant="danger"
              disabled={busy}
              onClick={() =>
                act(async () => {
                  await api("agents/" + enc(deleting), "DELETE");
                  setDeleting("");
                })
              }
            >
              确认删除
            </Button>
          </div>
        </Modal>
      )}
    </>
  );
}

export function ApprovalCard({ item }: { item: Run }) {
  const task = useData<Task>("tasks/" + item.task_id).data;
  const { act, busy } = useOp();
  const { notify } = useApp();
  const [receipt, edit] = useState(""),
    [confirmed, confirm] = useState(false);
  const gate = item.waiting_payload;
  function resolve(approved: boolean) {
    act(async () => {
      if (item.waiting_reason === "approval")
        await api("runs/" + item.id + "/resume", "POST", {
          approved,
          interrupt_id: gate.interrupt_id,
        });
      else {
        let output;
        try {
          output = JSON.parse(receipt);
        } catch {
          throw Error("请输入有效的 JSON 回执");
        }
        await api("runs/" + item.id + "/reconcile", "POST", {
          output,
          operation_id: gate.operation_id,
        });
      }
      notify(
        item.waiting_reason === "approval"
          ? approved
            ? "已批准执行"
            : "已拒绝执行"
          : "回执已确认",
      );
    });
  }
  return (
    <article className="panel pad">
      <div className="row gap-3 flex-wrap">
        <Role name={task?.agent ?? ""} />
        <h3>{task?.agent}</h3>
        <Status status={item.waiting_reason!} />
        <span className="spacer" />
        <span className="tiny">{date(item.created_at)}</span>
      </div>
      <p className="my-4 whitespace-pre-wrap">{task?.input}</p>
      <div className="row between flex-wrap">
        <button className="row gap-1 tiny" onClick={() => go("run/" + item.id)}>
          Run · {item.id.slice(0, 12)}
          <ArrowUpRight size={14} />
        </button>
        {item.root_run_id && (
          <button
            onClick={() => go("run/" + item.root_run_id)}
            className="tiny"
          >
            查看根任务 ↗
          </button>
        )}
      </div>
      {item.waiting_reason === "approval" ? (
        <>
          <Code data={gate.actions} />
          <div className="actions">
            <Button
              variant="danger"
              disabled={busy}
              onClick={() => resolve(false)}
            >
              <X />
              拒绝
            </Button>
            <Button
              variant="primary"
              disabled={busy}
              onClick={() => resolve(true)}
            >
              <Check />
              批准执行
            </Button>
          </div>
        </>
      ) : (
        <div className="fields mt-4">
          <div className="warning">
            外部操作结果未知，请先核实回执。操作 ID 为 {gate.operation_id}
          </div>
          <textarea
            value={receipt}
            onChange={(e) => edit(e.target.value)}
            placeholder="粘贴 JSON 回执"
          />
          <label className="row !flex-row">
            <input
              type="checkbox"
              checked={confirmed}
              onChange={(e) => confirm(e.target.checked)}
            />
            已从外部系统确认写入成功
          </label>
          <Button
            disabled={!receipt || busy || !confirmed}
            onClick={() => resolve(true)}
          >
            提交回执
          </Button>
        </div>
      )}
    </article>
  );
}
export function Approvals() {
  const { pending } = useApp();
  const [filter, set] = useState("");
  const rows = pending.filter((p) => !filter || filter === p.waiting_reason);
  return (
    <>
      <Heading title="审批中心">
        <Select
          label="待办类型"
          value={filter}
          onChange={(e) => set(e.target.value)}
        >
          <option value="">全部待办</option>
          <option value="approval">待审批</option>
          <option value="reconciliation">待对账</option>
        </Select>
      </Heading>
      {rows.length ? (
        <div className="cards approvals">
          {rows.map((p) => (
            <ApprovalCard
              item={p}
              key={
                p.id +
                (p.waiting_payload.interrupt_id ||
                  p.waiting_payload.operation_id)
              }
            />
          ))}
        </div>
      ) : (
        <div className="panel">
          <Empty>当前没有待处理的请求</Empty>
        </div>
      )}
    </>
  );
}

function Tree({ trace, root }: { trace: Trace; root: string }) {
  return (
    <div className="tree">
      <div className="row gap-3 py-3">
        <Role name={trace.agent} />
        <b>{trace.agent}</b>
        <Status status={trace.status} />
        <span className="spacer" />
        {trace.id !== root && (
          <Button size="sm" onClick={() => go("run/" + trace.id)}>
            详情
            <ArrowUpRight />
          </Button>
        )}
      </div>
      {trace.steps.map((step) => (
        <div className="branch" key={step.id}>
          <details>
            <summary>
              <ChevronRight size={15} />
              <span className="tiny">#{step.sequence}</span>
              <span>{step.name}</span>
              <code>{step.type}</code>
              <span className="spacer" />
              <Status status={step.status} />
              <span className="tiny">{duration(step.duration_ms)}</span>
            </summary>
            <div className="p-3 tiny">
              Step · {step.id}
              {step.attempts.map((a) => (
                <div key={a.id} className="row gap-3 mt-3 flex-wrap">
                  <CornerDownRight size={14} />
                  Attempt {a.attempt_no} · {a.reason}
                  <Status status={a.status} />
                  {duration(a.duration_ms)}{" "}
                  {a.usage &&
                    fmt(a.usage.input_tokens + a.usage.output_tokens) +
                      " Token"}
                  <span title={a.lg_task_id}>
                    LG · {a.lg_task_id.slice(0, 10)}
                  </span>
                </div>
              ))}
            </div>
          </details>
          {trace.children
            .filter((c) => c.parent_step_id === step.id)
            .map((c) => (
              <Tree trace={c} root={root} key={c.id} />
            ))}
        </div>
      ))}
    </div>
  );
}
function Logs({ rows }: { rows: Log[] }) {
  return (
    <div className="logs">
      {rows.map((e) => (
        <details key={e.sequence}>
          <summary>
            <ChevronRight size={14} />
            <span className="tiny">{date(e.created_at)}</span>
            <span className="muted">#{e.sequence}</span>
            <code>{e.event_type}</code>
            <span className="spacer" />
            <span className="tiny">{e.run_id?.slice(0, 10)}</span>
          </summary>
          <Code data={e} />
          {e.run_id && (
            <button
              className="positive mb-4"
              onClick={() => go("run/" + e.run_id)}
            >
              查看运行 ↗
            </button>
          )}
        </details>
      ))}
    </div>
  );
}
function Stream({ id, status }: { id: string; status: string }) {
  const [rows, set] = useState<Log[]>([]);
  const [state, label] = useState("正在连接");
  useEffect(() => {
    let cursor = 0,
      timer: number,
      disposed = false;
    const abort = new AbortController();
    set([]);
    async function open() {
      try {
        const r = await response(
          "runs/" + id + "/stream?tree=true&after=" + cursor,
          "GET",
          undefined,
          abort.signal,
        );
        const parser = createParser({
          onEvent(evt) {
            const event: Log = JSON.parse(evt.data);
            if (event.sequence > cursor) {
              cursor = event.sequence;
              set((previous) => [event, ...previous].slice(0, 500));
            }
          },
        });
        const reader = r.body!.pipeThrough(new TextDecoderStream()).getReader();
        label("实时接收");
        while (true) {
          const { done, value } = await reader.read();
          if (done) break;
          parser.feed(value);
        }
        if (!disposed) label("已同步");
      } catch {
        if (!disposed) {
          label("连接中断，正在重试");
          timer = window.setTimeout(open, 2500);
        }
      }
    }
    void open();
    return () => {
      disposed = true;
      abort.abort();
      clearTimeout(timer);
    };
  }, [id, status]);
  return (
    <>
      <div className="panel-head">
        <h2>执行事件</h2>
        <span className="tiny">
          {state} · 最近 {rows.length} 条
        </span>
      </div>
      <Logs rows={rows} />
    </>
  );
}
export function Events() {
  const { wid } = useApp();
  const [cursors, set] = useState<number[]>([]),
    [query, filter] = useState("");
  const before = cursors.at(-1);
  const logs = useData<Log[]>(
    "events?workspace_id=" +
      enc(wid) +
      "&limit=51" +
      (before ? "&before=" + before : ""),
    before ? 0 : 3000,
  );
  const page = (logs.data ?? []).slice(0, 50);
  return (
    <>
      <Heading title="事件日志">
        <input
          placeholder="筛选本页事件类型或 Run ID"
          value={query}
          onChange={(e) => filter(e.target.value)}
        />
      </Heading>
      <section className="panel">
        {page.length ? (
          <Logs
            rows={page.filter(
              (e) => e.event_type.includes(query) || e.run_id?.includes(query),
            )}
          />
        ) : (
          <Empty error={logs.error} loading={logs.isLoading} />
        )}
        <Pager
          page={cursors.length}
          more={(logs.data?.length ?? 0) > 50}
          set={(n) =>
            set(
              n < cursors.length
                ? cursors.slice(0, -1)
                : [...cursors, page.at(-1)!.sequence],
            )
          }
        />
      </section>
    </>
  );
}

type Totals = Usage & {
  missing_usage: number;
  calls: number;
  known_cost_usd: string;
  estimated_cost_usd: string | null;
};
type Report = Totals & {
  models: (Totals & { provider: string; model: string })[];
};
export function Usage({ id }: { id?: string }) {
  const { wid } = useApp();
  const q = useData<Report>(
    id ? "runs/" + id + "/usage" : "usage?workspace_id=" + enc(wid),
    12000,
  );
  const u = q.data;
  return (
    <>
      {!id && (
        <Heading title="用量与成本">
          <span className="muted">当前工作空间 · 全部时间</span>
        </Heading>
      )}
      {u ? (
        <>
          <div className="kpis">
            {["模型调用", "输入 Token", "输出 Token", "预估成本"].map(
              (key, i) => (
                <div className="panel kpi" key={key}>
                  <span className="muted">{key}</span>
                  <strong>
                    {
                      [
                        fmt(u.calls),
                        fmt(u.input_tokens),
                        fmt(u.output_tokens),
                        money(u.estimated_cost_usd),
                      ][i]
                    }
                  </strong>
                </div>
              ),
            )}
          </div>
          {u.estimated_cost_usd == null && (
            <p className="warning">
              单价或用量不完整，已知费用 {money(u.known_cost_usd)}
              ，缺少用量的尝试共 {u.missing_usage} 次。
            </p>
          )}
          <section className="panel">
            <div className="panel-head">
              <h2>模型明细</h2>
              <span className="tiny">费用单位 USD</span>
            </div>
            <div className="scroll">
              <table>
                <thead>
                  <tr>
                    {[
                      "模型",
                      "服务商",
                      "调用次数",
                      "输入 Token",
                      "输出 Token",
                      "预估费用",
                    ].map((h) => (
                      <th key={h}>{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {u.models.map((m) => (
                    <tr key={m.model + m.provider}>
                      <td>{m.model}</td>
                      <td>{m.provider}</td>
                      <td>{m.calls}</td>
                      <td>{fmt(m.input_tokens)}</td>
                      <td>{fmt(m.output_tokens)}</td>
                      <td>{money(m.estimated_cost_usd)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {!u.models.length && <Empty>尚无配置式模型调用</Empty>}
          </section>
        </>
      ) : (
        <Empty error={q.error} loading={q.isLoading} />
      )}
    </>
  );
}
export function Detail({ id }: { id: string }) {
  const { notify, agents } = useApp(),
    { act, busy } = useOp();
  const [tab, set] = useState("执行树"),
    [command, ask] = useState("");
  const path = "runs/" + enc(id);
  const q = useData<Run>(path, 2200);
  const r = q.data;
  const task = useData<Task>("tasks/" + r?.task_id, 0, !!r).data;
  const trace = useData<Trace>(
    path + "/trace",
    r?.duration_ms == null ? 2500 : 0,
  );
  const client = useQueryClient();
  useEffect(() => {
    if (r?.status)
      void client.invalidateQueries({ queryKey: [path + "/trace"] });
  }, [r?.status, path, client]);
  const pend = useData<Run[]>(
    path + "/pending",
    2000,
    !!r && r.status === "waiting",
  );
  const history = useData<Run[]>("runs?task_id=" + r?.task_id, 0, !!r);
  if (!r) return <Empty loading={q.isLoading} error={q.error} />;
  const ended = r.duration_ms != null;
  return (
    <>
      <Heading title="运行详情">
        <Button onClick={() => go("tasks")}>
          <ArrowLeft />
          任务中心
        </Button>
        {task?.evaluation_id && (
          <Button onClick={() => go("evaluations/" + task.evaluation_id)}>
            返回评测
          </Button>
        )}
        {r.root_run_id && (
          <Button onClick={() => go("run/" + r.root_run_id)}>根任务</Button>
        )}
        {ended ? (
          !r.parent_run_id &&
          task &&
          !task.evaluation_id && (
            <Button
              disabled={
                busy || !agents.find((a) => a.name === task?.agent)?.can_start
              }
              onClick={() =>
                act(async () =>
                  go(
                    "run/" +
                      (await api<Run>("tasks/" + r.task_id + "/rerun", "POST"))
                        .id,
                  ),
                )
              }
            >
              <RotateCcw />
              重新运行
            </Button>
          )
        ) : (
          <>
            {(!r.waiting_reason || r.waiting_reason === "subagent") && (
              <Button onClick={() => ask("recover")}>故障恢复</Button>
            )}
            <Button variant="danger" onClick={() => ask("cancel")}>
              <Square />
              取消运行
            </Button>
          </>
        )}
      </Heading>
      <section className="panel pad fields">
        <div className="row gap-3 flex-wrap">
          <Role name={task?.agent || ""} />
          <h2>{task?.agent}</h2>
          <Status status={r.waiting_reason || r.status} />
          <span className="spacer" />
          <Select
            label="运行历史"
            value={id}
            onChange={(e) => go("run/" + e.target.value)}
          >
            {history.data?.map((x) => (
              <option value={x.id} key={x.id}>
                Run #{x.run_no} · {date(x.created_at)}
              </option>
            ))}
          </Select>
        </div>
        <p className="whitespace-pre-wrap">{task?.input}</p>
        <div className="row muted gap-3 flex-wrap">
          <span className="row">
            Run · {id}
            <IconButton
              label="复制 Run ID"
              onClick={() =>
                act(async () => {
                  await navigator.clipboard.writeText(id);
                  notify("已复制 Run ID");
                })
              }
            >
              <Copy />
            </IconButton>
          </span>
          {duration(r.duration_ms)}
          {r.usage && (
            <span>
              {fmt(r.usage.input_tokens + r.usage.output_tokens)} Token
            </span>
          )}
        </div>
        {(r.error || r.output) && (
          <div className={"answer " + (r.error ? "negative" : "")}>
            {r.error || r.output}
          </div>
        )}
      </section>
      {r.status === "waiting" &&
        pend.data?.map((p) => (
          <ApprovalCard
            key={
              p.id +
              (p.waiting_payload.interrupt_id || p.waiting_payload.operation_id)
            }
            item={p}
          />
        ))}
      <div className="tabs">
        {["执行树", "实时事件", "用量与成本"].map((t) => (
          <button
            className={t === tab ? "selected" : ""}
            key={t}
            onClick={() => set(t)}
          >
            {t}
          </button>
        ))}
      </div>
      {tab === "执行树" ? (
        <section className="panel pad">
          {trace.data ? (
            <Tree trace={trace.data} root={id} />
          ) : (
            <Empty loading={trace.isLoading} error={trace.error} />
          )}
        </section>
      ) : tab === "实时事件" ? (
        <section className="panel">
          <Stream id={id} status={r.status} />
        </section>
      ) : (
        <Usage id={id} />
      )}
      {command && (
        <Modal
          title={command === "cancel" ? "确认取消运行？" : "恢复中断的执行？"}
          close={() => ask("")}
        >
          <p>
            {command === "cancel"
              ? "未完成的子任务也会被取消。已完成的操作将保留。"
              : "仅用于服务中断后遗留的运行。运行时会检查已有记录和检查点。"}
          </p>
          <div className="actions pt-4">
            <Button onClick={() => ask("")}>返回</Button>
            <Button
              disabled={busy}
              variant="primary"
              onClick={() =>
                act(async () => {
                  await api(path + "/" + command, "POST");
                  ask("");
                })
              }
            >
              确认
            </Button>
          </div>
        </Modal>
      )}
    </>
  );
}
