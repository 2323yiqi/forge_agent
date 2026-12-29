import { useState } from "react";
import {
  BookOpen,
  Bot,
  CheckCircle2,
  Cpu,
  Eye,
  Globe,
  Pencil,
  Plug,
  Plus,
  Power,
  RefreshCw,
  Search,
  ShieldAlert,
  Sparkles,
  Terminal,
  Trash2,
  Wrench,
} from "lucide-react";
import {
  type AgentOptions,
  type MCPServer,
  type MarketplaceData,
  type SkillStoreItem,
  api,
  enc,
  go,
  useApp,
  useData,
  useOp,
} from "./api";
import { Button, Empty, Heading, Modal, Select } from "./ui";
import { AgentFormModal, type AgentFormPreset } from "./runs";

function parseList(raw: string): string[] {
  return raw
    .split(/[\n,]/)
    .map((s) => s.trim())
    .filter(Boolean);
}

function parseKV(raw: string): Record<string, string> {
  const result: Record<string, string> = {};
  for (const line of raw.split("\n")) {
    const trimmed = line.trim();
    if (!trimmed || !trimmed.includes("=")) continue;
    const idx = trimmed.indexOf("=");
    const key = trimmed.slice(0, idx).trim();
    const val = trimmed.slice(idx + 1).trim();
    if (key) result[key] = val;
  }
  return result;
}

function formatKV(map: Record<string, string>): string {
  return Object.entries(map)
    .map(([k, v]) => `${k}=${v}`)
    .join("\n");
}

function MCPFormModal({
  editing,
  close,
}: {
  editing?: MCPServer;
  close: () => void;
}) {
  const isEdit = Boolean(editing);
  const { act, busy } = useOp();
  const { notify } = useApp();
  const [name, setName] = useState(editing?.name ?? "");
  const [displayName, setDisplayName] = useState(editing?.display_name ?? "");
  const [description, setDescription] = useState(editing?.description ?? "");
  const [category, setCategory] = useState(editing?.category ?? "通用");
  const [transport, setTransport] = useState<"stdio" | "http">(
    editing?.transport ?? "http",
  );
  const [enabled, setEnabled] = useState(editing?.enabled ?? true);
  const [command, setCommand] = useState(editing?.command ?? "${PYTHON}");
  const [argsText, setArgsText] = useState((editing?.args ?? []).join("\n"));
  const [envText, setEnvText] = useState(formatKV(editing?.env ?? {}));
  const [url, setUrl] = useState(editing?.url ?? "");
  const [headersText, setHeadersText] = useState(
    formatKV(editing?.headers ?? {}),
  );
  const [readOnlyText, setReadOnlyText] = useState(
    (editing?.read_only ?? []).join(", "),
  );
  const [internalWritesText, setInternalWritesText] = useState(
    (editing?.internal_writes ?? []).join(", "),
  );
  const [version, setVersion] = useState(editing?.version ?? "1");

  const validName = /^[a-zA-Z0-9_-]{1,64}$/.test(name.trim());
  const validEndpoint =
    transport === "stdio" ? command.trim().length > 0 : url.trim().length > 0;
  const canSubmit = validName && validEndpoint && !busy;

  return (
    <Modal
      wide
      title={isEdit ? "配置 MCP 服务 · " + editing!.name : "接入 MCP 服务"}
      close={close}
    >
      <div className="stack gap-3">
        <div className="row gap-3">
          {!isEdit && (
            <label className="stack gap-1 flex-1">
              <span className="tiny">服务标识（工具前缀，如 erp / crm）</span>
              <input
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="例如 erp 或 oa_calendar"
              />
            </label>
          )}
          <label className="stack gap-1 flex-1">
            <span className="tiny">展示名称</span>
            <input
              value={displayName}
              onChange={(e) => setDisplayName(e.target.value)}
              placeholder="例如 企业 ERP MCP 服务"
            />
          </label>
          <label className="stack gap-1 w-32">
            <span className="tiny">分类</span>
            <input
              value={category}
              onChange={(e) => setCategory(e.target.value)}
              placeholder="财务 / 人力资源"
            />
          </label>
        </div>

        <label className="stack gap-1">
          <span className="tiny">能力说明</span>
          <input
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="说明该 MCP 服务提供的外部系统能力与使用场景..."
          />
        </label>

        <div className="row gap-3">
          <label className="stack gap-1 w-44">
            <span className="tiny">传输协议</span>
            <Select
              label="传输协议"
              value={transport}
              onChange={(e) => setTransport(e.target.value as "stdio" | "http")}
            >
              <option value="http">Streamable HTTP（远程服务）</option>
              <option value="stdio">Stdio（本地子进程）</option>
            </Select>
          </label>
          <label className="stack gap-1 w-28">
            <span className="tiny">版本号</span>
            <input
              value={version}
              onChange={(e) => setVersion(e.target.value)}
              placeholder="1"
            />
          </label>
          <label className="row gap-2 cursor-pointer pt-5">
            <input
              type="checkbox"
              checked={enabled}
              onChange={(e) => setEnabled(e.target.checked)}
            />
            <span>保存后立即启用连接</span>
          </label>
        </div>

        {transport === "http" ? (
          <>
            <label className="stack gap-1">
              <span className="tiny">
                MCP Endpoint URL（支持 ${"{ENV_VAR}"} 环境变量占位）
              </span>
              <input
                value={url}
                onChange={(e) => setUrl(e.target.value)}
                placeholder="例如 https://erp-mcp.internal/mcp"
              />
            </label>
            <label className="stack gap-1">
              <span className="tiny">
                请求头（每行 KEY=VALUE，推荐使用 Bearer ${"{ERP_MCP_TOKEN}"}）
              </span>
              <textarea
                rows={3}
                value={headersText}
                onChange={(e) => setHeadersText(e.target.value)}
                placeholder="Authorization=Bearer ${ERP_MCP_TOKEN}"
              />
            </label>
          </>
        ) : (
          <>
            <label className="stack gap-1">
              <span className="tiny">
                启动命令（支持 ${"{PYTHON}"} 表示当前环境 Python）
              </span>
              <input
                value={command}
                onChange={(e) => setCommand(e.target.value)}
                placeholder="${PYTHON} 或 npx"
              />
            </label>
            <label className="stack gap-1">
              <span className="tiny">命令行参数（每行一个参数）</span>
              <textarea
                rows={3}
                value={argsText}
                onChange={(e) => setArgsText(e.target.value)}
                placeholder={"-m\nforge_app.mcp_servers.finance"}
              />
            </label>
            <label className="stack gap-1">
              <span className="tiny">额外环境变量（每行 KEY=VALUE）</span>
              <textarea
                rows={2}
                value={envText}
                onChange={(e) => setEnvText(e.target.value)}
                placeholder="ERP_ENV=production"
              />
            </label>
          </>
        )}

        <div className="row gap-3">
          <label className="stack gap-1 flex-1">
            <span className="tiny">只读工具白名单（逗号分隔，免审批）</span>
            <input
              value={readOnlyText}
              onChange={(e) => setReadOnlyText(e.target.value)}
              placeholder="例如 get_claim, verify_invoice"
            />
          </label>
          <label className="stack gap-1 flex-1">
            <span className="tiny">低危内部写入（逗号分隔，免审批）</span>
            <input
              value={internalWritesText}
              onChange={(e) => setInternalWritesText(e.target.value)}
              placeholder="例如 tag_candidate"
            />
          </label>
        </div>
        <p className="tiny muted">
          安全策略：未列入上述白名单的远端工具默认标记为高危外部写入（强制人工审批，并透传
          operation_id 用于幂等对账）。
        </p>

        <div className="actions pt-2">
          <Button onClick={close}>取消</Button>
          <Button
            variant="primary"
            disabled={!canSubmit}
            onClick={() =>
              act(async () => {
                const payload = {
                  display_name: displayName.trim() || name.trim(),
                  description: description.trim(),
                  category: category.trim() || "通用",
                  transport,
                  enabled,
                  command: transport === "stdio" ? command.trim() : null,
                  args:
                    transport === "stdio"
                      ? argsText
                          .split("\n")
                          .map((s) => s.trim())
                          .filter(Boolean)
                      : [],
                  env: transport === "stdio" ? parseKV(envText) : {},
                  url: transport === "http" ? url.trim() : null,
                  headers: transport === "http" ? parseKV(headersText) : {},
                  read_only: parseList(readOnlyText),
                  internal_writes: parseList(internalWritesText),
                  version: version.trim() || "1",
                };
                if (isEdit && editing) {
                  await api(
                    "marketplace/mcp/" + enc(editing.name),
                    "PUT",
                    payload,
                  );
                  notify("MCP 配置已更新");
                } else {
                  await api("marketplace/mcp", "POST", {
                    name: name.trim(),
                    ...payload,
                  });
                  notify("MCP 服务已接入");
                }
                close();
              })
            }
          >
            {isEdit ? "保存并应用" : "接入并保存"}
          </Button>
        </div>
      </div>
    </Modal>
  );
}

function SkillFormModal({
  editing,
  allTools,
  close,
}: {
  editing?: SkillStoreItem;
  allTools: { name: string; description: string }[];
  close: () => void;
}) {
  const isEdit = Boolean(editing);
  const { act, busy } = useOp();
  const { notify } = useApp();
  const [name, setName] = useState(editing?.name ?? "");
  const [version, setVersion] = useState(editing?.version ?? "1.0");
  const [description, setDescription] = useState(editing?.description ?? "");
  const [selectedTools, setSelectedTools] = useState<string[]>(
    editing?.requires_tools ?? [],
  );
  const [instructions, setInstructions] = useState(editing?.instructions ?? "");

  const toggleTool = (toolName: string) =>
    setSelectedTools(
      selectedTools.includes(toolName)
        ? selectedTools.filter((x) => x !== toolName)
        : [...selectedTools, toolName],
    );

  const validName = /^[a-zA-Z0-9_-]{1,64}$/.test(name.trim());
  const canSubmit =
    validName &&
    description.trim().length > 0 &&
    instructions.trim().length > 0 &&
    !busy;

  return (
    <Modal
      wide
      title={isEdit ? "编辑技能 · " + editing!.name : "新建岗位技能 (Skill)"}
      close={close}
    >
      <div className="stack gap-3">
        <div className="row gap-3">
          {!isEdit && (
            <label className="stack gap-1 flex-1">
              <span className="tiny">技能标识（如 contract-review）</span>
              <input
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="仅字母、数字、下划线、连字符"
              />
            </label>
          )}
          <label className="stack gap-1 w-32">
            <span className="tiny">版本</span>
            <input
              value={version}
              onChange={(e) => setVersion(e.target.value)}
              placeholder="1.0"
            />
          </label>
        </div>
        <label className="stack gap-1">
          <span className="tiny">技能简介（写入 SKILL.md frontmatter）</span>
          <input
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="简明描述该 SOP 技能的适用场景与核查红线..."
          />
        </label>
        {allTools.length > 0 && (
          <div className="stack gap-1">
            <span className="tiny">
              依赖工具（requires.tools · 已选 {selectedTools.length} 项）
            </span>
            <div className="stack gap-1 max-h-36 overflow-y-auto panel pad">
              {allTools.map((t) => (
                <label className="row gap-2 cursor-pointer" key={t.name}>
                  <input
                    type="checkbox"
                    checked={selectedTools.includes(t.name)}
                    onChange={() => toggleTool(t.name)}
                  />
                  <code>{t.name}</code>
                  <span className="muted tiny truncate">{t.description}</span>
                </label>
              ))}
            </div>
          </div>
        )}
        <label className="stack gap-1">
          <span className="tiny">SOP 规范正文（Markdown）</span>
          <textarea
            rows={10}
            value={instructions}
            onChange={(e) => setInstructions(e.target.value)}
            placeholder={"# 岗位操作规范\n\n## 1. 核查步骤\n1. ...\n\n## 2. 合规红线\n- ..."}
          />
        </label>
        <div className="actions pt-2">
          <Button onClick={close}>取消</Button>
          <Button
            variant="primary"
            disabled={!canSubmit}
            onClick={() =>
              act(async () => {
                const payload = {
                  description: description.trim(),
                  version: version.trim() || "1.0",
                  requires_tools: selectedTools,
                  instructions: instructions.trim(),
                };
                if (isEdit && editing) {
                  await api(
                    "marketplace/skills/" + enc(editing.name),
                    "PUT",
                    payload,
                  );
                  notify("技能已更新并同步到关联数字员工");
                } else {
                  await api("marketplace/skills", "POST", {
                    name: name.trim(),
                    ...payload,
                  });
                  notify("技能已发布到能力市场");
                }
                close();
              })
            }
          >
            {isEdit ? "保存并同步" : "发布技能"}
          </Button>
        </div>
      </div>
    </Modal>
  );
}

export function Marketplace() {
  const { notify } = useApp();
  const { act, busy } = useOp();
  const market = useData<MarketplaceData>("marketplace", 15000);
  const options = useData<AgentOptions>("agent-options").data;

  const [tab, setTab] = useState<"all" | "mcp" | "skills" | "builtin">("all");
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState("");

  const [creatingMcp, setCreatingMcp] = useState(false);
  const [editingMcp, setEditingMcp] = useState<MCPServer | null>(null);
  const [deletingMcp, setDeletingMcp] = useState<MCPServer | null>(null);

  const [creatingSkill, setCreatingSkill] = useState(false);
  const [editingSkill, setEditingSkill] = useState<SkillStoreItem | null>(null);
  const [previewSkill, setPreviewSkill] = useState<SkillStoreItem | null>(null);
  const [deletingSkill, setDeletingSkill] = useState<SkillStoreItem | null>(
    null,
  );
  const [agentPreset, setAgentPreset] = useState<AgentFormPreset | null>(null);

  if (!market.data) {
    return <Empty loading={market.isLoading} error={market.error} />;
  }

  const data = market.data;
  const q = query.trim().toLowerCase();
  const categories = Array.from(
    new Set(data.mcp_servers.map((s) => s.category).filter(Boolean)),
  );

  const matches = (...fields: (string | null | undefined)[]) =>
    !q || fields.some((f) => (f || "").toLowerCase().includes(q));

  const mcpList = data.mcp_servers.filter(
    (s) =>
      (!category || s.category === category) &&
      matches(
        s.name,
        s.display_name,
        s.description,
        s.category,
        ...s.tools.map((t) => t.name + " " + t.description),
      ),
  );

  const skillList = data.skills.filter((s) =>
    matches(s.name, s.description, s.instructions, ...s.requires_tools),
  );

  const builtinList = data.builtin_tools.filter((t) =>
    matches(t.name, t.description),
  );

  const connectedCount = data.mcp_servers.filter((s) => s.connected).length;
  const liveToolCount =
    data.builtin_tools.length +
    data.mcp_servers.reduce((acc, s) => acc + s.tools.length, 0);

  const allLiveTools = [
    ...data.builtin_tools,
    ...data.mcp_servers.flatMap((s) => s.tools),
  ];

  return (
    <>
      <Heading title="能力市场">
        <span className="muted">
          {connectedCount}/{data.mcp_servers.length} MCP 已连接 ·{" "}
          {liveToolCount} 个工具 · {data.skills.length} 个技能
        </span>
        {data.mcp_enabled && (
          <Button
            size="sm"
            variant="primary"
            onClick={() => setCreatingMcp(true)}
          >
            <Plus />
            接入 MCP 服务
          </Button>
        )}
        {data.skills_enabled && (
          <Button size="sm" onClick={() => setCreatingSkill(true)}>
            <Sparkles />
            新建技能
          </Button>
        )}
      </Heading>

      <div className="panel">
        <div className="toolbar">
          <div className="search-field flex-1 min-w-52">
            <Search size={15} />
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="搜索 MCP 服务、工具名称、岗位技能或 SOP 关键词..."
            />
          </div>
          {categories.length > 0 && (tab === "all" || tab === "mcp") && (
            <Select
              label="按分类筛选"
              value={category}
              onChange={(e) => setCategory(e.target.value)}
            >
              <option value="">全部分类</option>
              {categories.map((c) => (
                <option value={c} key={c}>
                  {c}
                </option>
              ))}
            </Select>
          )}
        </div>
        <div className="tabs px-5">
          <button
            className={tab === "all" ? "selected" : ""}
            onClick={() => setTab("all")}
          >
            全部能力
          </button>
          <button
            className={tab === "mcp" ? "selected" : ""}
            onClick={() => setTab("mcp")}
          >
            MCP 服务 ({mcpList.length})
          </button>
          <button
            className={tab === "skills" ? "selected" : ""}
            onClick={() => setTab("skills")}
          >
            岗位技能 ({skillList.length})
          </button>
          <button
            className={tab === "builtin" ? "selected" : ""}
            onClick={() => setTab("builtin")}
          >
            内置工具 ({builtinList.length})
          </button>
        </div>
      </div>

      {(tab === "all" || tab === "mcp") && (
        <section className="stack gap-3">
          <div className="row between">
            <h2>MCP 工具连接器（来自 mcp.yaml）</h2>
            <span className="tiny muted">
              热启停外部业务连接器，工具实时同步到数字员工装配池
            </span>
          </div>
          {mcpList.length ? (
            <div className="cards">
              {mcpList.map((s) => (
                <article
                  className="panel pad flex flex-col gap-4"
                  key={s.name}
                >
                  <div className="row gap-3">
                    <span
                      className="role large"
                      style={{
                        color: s.connected
                          ? "#35d4be"
                          : s.status === "error"
                            ? "#ff7785"
                            : "#929dad",
                        background: s.connected
                          ? "#35d4be1b"
                          : s.status === "error"
                            ? "#ff77851b"
                            : "#929dad1b",
                      }}
                    >
                      {s.transport === "http" ? (
                        <Globe size={20} />
                      ) : (
                        <Terminal size={20} />
                      )}
                    </span>
                    <div className="min-w-0 flex-1">
                      <div className="row gap-2 flex-wrap">
                        <h3 className="truncate">{s.display_name}</h3>
                        <span className="badge">{s.category}</span>
                      </div>
                      <p className="tiny truncate">
                        <code>{s.name}</code> ·{" "}
                        {s.transport === "http" ? "HTTP MCP" : "Stdio MCP"} · v
                        {s.version}
                      </p>
                    </div>
                    <span
                      className={
                        "status " +
                        (s.status === "connected"
                          ? "succeeded"
                          : s.status === "error"
                            ? "failed"
                            : "")
                      }
                    >
                      <i />
                      {s.status === "connected"
                        ? "已连接"
                        : s.status === "error"
                          ? "连接异常"
                          : "未启用"}
                    </span>
                  </div>

                  <p className="muted">
                    {s.description || "未填写 MCP 服务描述"}
                  </p>

                  {s.error && <div className="warning tiny">{s.error}</div>}

                  <div className="stack gap-1.5">
                    <span className="tiny muted">
                      {s.connected
                        ? `已发现 ${s.tools.length} 个工具`
                        : "启用连接后自动发现工具列表"}
                    </span>
                    {s.tools.length > 0 && (
                      <div className="row gap-1.5 flex-wrap">
                        {s.tools.map((t) => (
                          <span
                            className="row gap-1"
                            key={t.name}
                            title={t.description}
                          >
                            <code>{t.name}</code>
                            {(t.write || t.requires_approval) && (
                              <span
                                className="badge badge-warn"
                                title="高危外部写入，强制人工审批"
                              >
                                <ShieldAlert size={11} />
                                审批
                              </span>
                            )}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>

                  {s.used_by_agents.length > 0 && (
                    <div className="row gap-1.5 flex-wrap tiny">
                      <span className="muted">已装配员工:</span>
                      {s.used_by_agents.map((a) => (
                        <button
                          key={a}
                          className="badge badge-ok"
                          onClick={() => go("agents/" + enc(a))}
                        >
                          <Bot size={11} />
                          {a}
                        </button>
                      ))}
                    </div>
                  )}

                  <div className="actions mt-auto pt-2 separated">
                    {data.mcp_enabled && (
                      <>
                        <Button
                          size="sm"
                          variant={s.enabled ? "outline" : "primary"}
                          disabled={busy}
                          onClick={() =>
                            act(async () => {
                              await api(
                                "marketplace/mcp/" + enc(s.name) + "/toggle",
                                "POST",
                                { enabled: !s.enabled },
                              );
                              notify(
                                s.enabled
                                  ? `已停用 ${s.display_name}`
                                  : `已启用 ${s.display_name}`,
                              );
                            })
                          }
                        >
                          <Power />
                          {s.enabled ? "停用" : "启用安装"}
                        </Button>
                        {s.enabled && (
                          <Button
                            size="sm"
                            disabled={busy}
                            onClick={() =>
                              act(async () => {
                                await api(
                                  "marketplace/mcp/" +
                                    enc(s.name) +
                                    "/reconnect",
                                  "POST",
                                );
                                notify(`已重新连接 ${s.display_name}`);
                              })
                            }
                          >
                            <RefreshCw />
                            刷新
                          </Button>
                        )}
                        <Button size="sm" onClick={() => setEditingMcp(s)}>
                          <Pencil />
                          配置
                        </Button>
                        <Button size="sm" onClick={() => setDeletingMcp(s)}>
                          <Trash2 />
                        </Button>
                      </>
                    )}
                    {s.connected && s.tools.length > 0 && options?.enabled && (
                      <Button
                        size="sm"
                        variant="primary"
                        onClick={() =>
                          setAgentPreset({
                            description: `基于 ${s.display_name} 的数字员工`,
                            tools: s.tools.map((t) => t.name),
                          })
                        }
                      >
                        <Plug />
                        装配新员工
                      </Button>
                    )}
                  </div>
                </article>
              ))}
            </div>
          ) : (
            <div className="panel">
              <Empty>
                {data.mcp_enabled
                  ? "暂无匹配的 MCP 服务，点击右上角「接入 MCP 服务」添加"
                  : "当前服务未挂载 mcp.yaml 配置文件"}
              </Empty>
            </div>
          )}
        </section>
      )}

      {(tab === "all" || tab === "skills") && (
        <section className="stack gap-3">
          <div className="row between">
            <h2>岗位技能包（Skills · SOP 与制度库）</h2>
            <span className="tiny muted">
              将业务红线与操作手册封装为可复用技能包，按需装配到多个数字员工
            </span>
          </div>
          {skillList.length ? (
            <div className="cards">
              {skillList.map((skill) => (
                <article
                  className="panel pad flex flex-col gap-4"
                  key={skill.name}
                >
                  <div className="row gap-3">
                    <span
                      className="role large"
                      style={{ color: "#9183ff", background: "#9183ff1b" }}
                    >
                      <BookOpen size={20} />
                    </span>
                    <div className="min-w-0 flex-1">
                      <h3 className="truncate">{skill.name}</h3>
                      <p className="tiny">v{skill.version} · Skill SOP</p>
                    </div>
                    <span
                      className={
                        "status " + (skill.ready ? "succeeded" : "failed")
                      }
                    >
                      <i />
                      {skill.ready ? "就绪" : "缺依赖工具"}
                    </span>
                  </div>

                  <p className="muted">{skill.description}</p>

                  {skill.requires_tools.length > 0 && (
                    <div className="stack gap-1.5">
                      <span className="tiny muted">依赖工具</span>
                      <div className="row gap-1.5 flex-wrap">
                        {skill.requires_tools.map((t) => {
                          const missing = skill.missing_tools.includes(t);
                          return (
                            <code
                              key={t}
                              className={missing ? "code-missing" : ""}
                              title={
                                missing
                                  ? "当前工具池中缺少该工具，请先启用对应 MCP 服务"
                                  : "工具已就绪"
                              }
                            >
                              {t}
                              {missing ? " (未就绪)" : ""}
                            </code>
                          );
                        })}
                      </div>
                    </div>
                  )}

                  {skill.used_by_agents.length > 0 && (
                    <div className="row gap-1.5 flex-wrap tiny">
                      <span className="muted">已装配员工:</span>
                      {skill.used_by_agents.map((a) => (
                        <button
                          key={a}
                          className="badge badge-ok"
                          onClick={() => go("agents/" + enc(a))}
                        >
                          <Bot size={11} />
                          {a}
                        </button>
                      ))}
                    </div>
                  )}

                  <div className="actions mt-auto pt-2 separated">
                    <Button size="sm" onClick={() => setPreviewSkill(skill)}>
                      <Eye />
                      查看 SOP
                    </Button>
                    {data.skills_enabled && (
                      <>
                        <Button
                          size="sm"
                          onClick={() => setEditingSkill(skill)}
                        >
                          <Pencil />
                          编辑
                        </Button>
                        <Button
                          size="sm"
                          onClick={() => setDeletingSkill(skill)}
                        >
                          <Trash2 />
                        </Button>
                      </>
                    )}
                    {skill.ready && options?.enabled && (
                      <Button
                        size="sm"
                        variant="primary"
                        onClick={() =>
                          setAgentPreset({
                            description: `装配 ${skill.name} 的数字员工`,
                            instructions: `你是专业数字员工，执行任务前务必先调用 load_skill("${skill.name}") 加载规范，严格按 SOP 执行。`,
                            skills: [skill.name],
                            tools: skill.requires_tools,
                          })
                        }
                      >
                        <CheckCircle2 />
                        装配新员工
                      </Button>
                    )}
                  </div>
                </article>
              ))}
            </div>
          ) : (
            <div className="panel">
              <Empty>暂无匹配的岗位技能</Empty>
            </div>
          )}
        </section>
      )}

      {(tab === "all" || tab === "builtin") && (
        <section className="stack gap-3">
          <div className="row between">
            <h2>平台内置基础工具</h2>
            <span className="tiny muted">
              随运行时内置提供的本地通用工具，可直接勾选装配
            </span>
          </div>
          {builtinList.length ? (
            <div className="cards">
              {builtinList.map((tool) => (
                <article
                  className="panel pad flex flex-col gap-3"
                  key={tool.name}
                >
                  <div className="row gap-3">
                    <span
                      className="role"
                      style={{ color: "#529bf5", background: "#529bf51b" }}
                    >
                      <Wrench size={16} />
                    </span>
                    <div className="min-w-0 flex-1">
                      <code className="truncate">{tool.name}</code>
                    </div>
                    <span className="badge">
                      <Cpu size={11} />
                      内置
                    </span>
                    {(tool.write || tool.requires_approval) && (
                      <span className="badge badge-warn">需审批</span>
                    )}
                  </div>
                  <p className="muted tiny">
                    {tool.description || "无工具描述"}
                  </p>
                </article>
              ))}
            </div>
          ) : (
            <div className="panel">
              <Empty>暂无匹配的内置工具</Empty>
            </div>
          )}
        </section>
      )}

      {creatingMcp && <MCPFormModal close={() => setCreatingMcp(false)} />}
      {editingMcp && (
        <MCPFormModal
          editing={editingMcp}
          close={() => setEditingMcp(null)}
        />
      )}
      {deletingMcp && (
        <Modal
          title={"移除 MCP 服务 · " + deletingMcp.name}
          close={() => setDeletingMcp(null)}
        >
          <p className="muted">
            将从 <code>mcp.yaml</code> 中移除{" "}
            <strong>{deletingMcp.display_name}</strong>{" "}
            并断开连接。若仍有数字员工绑定其工具，请先解除绑定或停用。
          </p>
          <div className="actions pt-4">
            <Button onClick={() => setDeletingMcp(null)}>取消</Button>
            <Button
              variant="danger"
              disabled={busy}
              onClick={() =>
                act(async () => {
                  await api(
                    "marketplace/mcp/" + enc(deletingMcp.name),
                    "DELETE",
                  );
                  notify(`已移除 ${deletingMcp.display_name}`);
                  setDeletingMcp(null);
                })
              }
            >
              确认移除
            </Button>
          </div>
        </Modal>
      )}

      {creatingSkill && (
        <SkillFormModal
          allTools={allLiveTools}
          close={() => setCreatingSkill(false)}
        />
      )}
      {editingSkill && (
        <SkillFormModal
          editing={editingSkill}
          allTools={allLiveTools}
          close={() => setEditingSkill(null)}
        />
      )}
      {previewSkill && (
        <Modal
          wide
          title={`技能 SOP · ${previewSkill.name} (v${previewSkill.version})`}
          close={() => setPreviewSkill(null)}
        >
          <div className="stack gap-3">
            <p className="muted">{previewSkill.description}</p>
            {previewSkill.requires_tools.length > 0 && (
              <div className="row gap-2 flex-wrap tiny">
                <span className="muted">依赖工具:</span>
                {previewSkill.requires_tools.map((t) => (
                  <code key={t}>{t}</code>
                ))}
              </div>
            )}
            <pre>{previewSkill.instructions}</pre>
            <div className="actions">
              <Button onClick={() => setPreviewSkill(null)}>关闭</Button>
            </div>
          </div>
        </Modal>
      )}
      {deletingSkill && (
        <Modal
          title={"卸载技能 · " + deletingSkill.name}
          close={() => setDeletingSkill(null)}
        >
          <p className="muted">
            将永久删除技能目录 <code>skills/{deletingSkill.name}</code>
            。若仍有数字员工挂载该技能，请先从角色中取消勾选。
          </p>
          <div className="actions pt-4">
            <Button onClick={() => setDeletingSkill(null)}>取消</Button>
            <Button
              variant="danger"
              disabled={busy}
              onClick={() =>
                act(async () => {
                  await api(
                    "marketplace/skills/" + enc(deletingSkill.name),
                    "DELETE",
                  );
                  notify(`已卸载技能 ${deletingSkill.name}`);
                  setDeletingSkill(null);
                })
              }
            >
              确认卸载
            </Button>
          </div>
        </Modal>
      )}

      {agentPreset && options?.enabled && (
        <AgentFormModal
          options={options}
          preset={agentPreset}
          close={() => setAgentPreset(null)}
          onSaved={(savedName) => {
            notify(`数字员工 ${savedName} 已创建并装配完成`);
            go("agents/" + enc(savedName));
          }}
        />
      )}
    </>
  );
}
