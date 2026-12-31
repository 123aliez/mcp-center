# grok-search-mcp 适配层：上游仅支持 stdio + 嵌套配置，这里转成 streamable HTTP，
# 并读取 mcp-admin 写入的扁平 data/grok/config.json（每次调用现读，改 Key/模型即时生效）。
# 配置目录只读挂载，写者唯一 = mcp-admin。业务会话存于进程内存，必须保持单进程单副本。
import json
import os
from pathlib import Path

from grok_search_mcp import server
from grok_search_mcp.config import AppConfig, FirecrawlConfig, GrokConfig, TavilyConfig
from mcp.server.transport_security import TransportSecuritySettings
from starlette.responses import JSONResponse

CFG = Path(os.environ.get("GROK_CONFIG_FILE", "/app/data/config.json"))


def load_config(config_path=None):
    raw = json.loads(CFG.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("config.json 顶层必须是对象")

    def get(key, default=""):
        value = raw.get(key)
        return value.strip() if isinstance(value, str) and value.strip() else default

    return AppConfig(
        grok=GrokConfig(
            api_url=get("GROK_API_URL").rstrip("/"),
            api_key=get("GROK_API_KEY"),
            model=get("GROK_MODEL", "grok-chat-fast"),
            api_mode="responses",
            # 实测声明 x_search 后上游会触发降级重试；只声明 web_search，上游仍可自行搜索 X
            enable_x_search=False,
        ),
        tavily=TavilyConfig(api_key=get("TAVILY_API_KEY")),
        firecrawl=FirecrawlConfig(api_key=get("FIRECRAWL_API_KEY")),
        config_path=CFG,
        config_file_exists=True,
    )


# server.py 以模块全局名引用 load_config，替换即对全部工具生效
server.load_config = load_config
mcp = server.mcp

# toggle_builtin_tools 只会改容器内文件；switch_model 会让普通 Token 改全局默认模型
for tool in ("toggle_builtin_tools", "switch_model"):
    mcp.remove_tool(tool)


@mcp.custom_route("/healthz", methods=["GET"])
async def healthz(_request):
    try:
        load_config().grok.validate()
    except Exception as exc:
        return JSONResponse({"ok": False, "error": type(exc).__name__}, status_code=503)
    return JSONResponse({"ok": True})


def env_list(name):
    return [v.strip() for v in os.environ.get(name, "").split(",") if v.strip()]


hosts = env_list("MCP_ALLOWED_HOSTS")
mcp.settings.host = os.environ.get("MCP_HTTP_HOST", "0.0.0.0")
mcp.settings.port = int(os.environ.get("MCP_HTTP_PORT", "8321"))
mcp.settings.stateless_http = True
mcp.settings.transport_security = TransportSecuritySettings(
    allowed_hosts=["localhost", "127.0.0.1", "localhost:*", "127.0.0.1:*", *hosts],
    allowed_origins=[f"https://{h}" for h in hosts],
)

mcp.run(transport="streamable-http")
