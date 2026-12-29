"""业务工具池统一注册入口。"""

from forge_agent import Tool
from forge_app.tools.ashare import build_ashare_tools
from forge_app.tools.finance import build_finance_tools
from forge_app.tools.hr import build_hr_tools


def build_builtin_tools() -> dict[str, Tool]:
    """返回平台内置基础工具（不包含已抽离为 MCP Server 的业务连接器）。"""
    return build_ashare_tools()


def build_tool_pool(*, include_demo_fallback: bool = True) -> dict[str, Tool]:
    """返回本地工具池；离线 CLI 或无 mcp.yaml 时可回退包含 finance/hr 演示工具。"""
    tools: dict[str, Tool] = {}
    tools.update(build_ashare_tools())
    if include_demo_fallback:
        tools.update(build_finance_tools())
        tools.update(build_hr_tools())
    return tools


__all__ = [
    "build_ashare_tools",
    "build_builtin_tools",
    "build_finance_tools",
    "build_hr_tools",
    "build_tool_pool",
]
