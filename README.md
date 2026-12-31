# mcp-center

多 MCP 统一网关：**一个域名 + 一套 Token 鉴权 + 一个管理界面**，托管任意多个 MCP 服务。客户端零安装，一条 URL + Bearer Token 接入。

当前部署为 **4 个容器**：mcp-admin、GrokSearch、Amap、Zotero。CodexMCP 已下线，源码仅保留作历史参考。

```text
https://mcp.example.com
         │
Nginx（TLS + 路径分流）── auth_request → mcp-admin :8330
         ├── /grok/   → GrokSearch :8321
         ├── /amap/   → Amap Maps  :8323
         ├── /zotero/ → Zotero     :8324
         └── /admin  → mcp-admin  :8330

每个容器使用独立网络；后端端口仅监听 127.0.0.1。
```

## 特性

- **统一鉴权**：Nginx `auth_request` 子请求 → mcp-admin `/verify`（HMAC-SHA256 Token 摘要存储，明文仅创建时展示一次）；**按路径授权**（一个 Token 只能调指定 MCP）；吊销即时生效；mcp-admin 不可达时 fail-closed
- **统一管理界面**：`/admin` 密码登录（bcrypt + 首设防抢注 + CSRF 防护 + 登录限速），各 MCP 一张配置卡片；GrokSearch 保存配置后热生效，Amap/Zotero 保存后需重启对应容器
- **模型下拉框**：GrokSearch 填 API URL/Key 后可从上游拉取模型列表，下拉选择
- **网络隔离**：每容器独立 Docker 网络，互不可达；端口仅绑 `127.0.0.1`，对外唯一入口 Nginx

## 路径规划

| 路径 | 指向 | 端口 |
|------|------|------|
| `/grok/mcp` | carroxaitech/grok-search-mcp + HTTP 适配层（web_search / web_fetch / plan_* 等 11 工具） | 127.0.0.1:8321 |
| `/amap/mcp` | Amap Maps（高德地图 16 工具：地理编码/路线/天气/POI） | 127.0.0.1:8323 |
| `/zotero/mcp` | Zotero（文献库检索/元数据/全文 3 工具） | 127.0.0.1:8324 |
| `/admin` | mcp-admin 管理界面 | 127.0.0.1:8330 |
| `/NNNN/mcp` | 未来 MCP（8325+ 递增预留） | 127.0.0.1:83XX |

## 目录结构

```
mcp-center/
├── docker-compose.yml      # 四服务 + 各自独立网络
├── mcp-admin/
│   ├── app.py              # 自研管理/鉴权服务（FastAPI 单文件）
│   ├── Dockerfile
│   └── requirements.txt
├── groksearch/Dockerfile   # 钉上游 commit SHA 构建，wrapper.py 转 streamable HTTP
├── codexmcp/Dockerfile     # 历史源码，当前 compose 不部署 CodexMCP
├── amapmcp/                # 零 fork 模式：PyPI 直装 + wrapper
│   ├── Dockerfile          #   amap-mcp-server==0.1.11（mcp 1.x）
│   └── wrapper.py          #   读 config.json 注入 env → streamable-http
├── zoteromcp/              # 同上模式
│   ├── Dockerfile          #   zotero-mcp==0.3.1（mcp 2.x）
│   └── wrapper.py
├── .gitignore              # secrets/data/backups/.env 不入库
└── (运行时生成) data/ secrets/ logs/ backups/
```

## 部署

依赖：Docker + Compose、Nginx（需 `--with-http_auth_request_module`）、acme.sh（或任意 ACME 客户端）。

> **脱敏说明**：仓库中的域名统一为 `mcp.example.com` / `api.example.com` 占位。部署时请替换：
> - `mcp-admin/app.py` 中 `VERIFY_REALM` 与管理页标题里的域名（仅展示用途）
> - Nginx vhost 的 `server_name` 与证书路径

```bash
# 1. 目录与密钥（新部署；备份、.env 与密钥不提交仓库）
umask 077
mkdir -p data/{grok,amap,zotero,admin} secrets
openssl rand -hex 32 > secrets/token_hmac_pepper   # Token HMAC pepper（0600）
openssl rand -hex 16 > /tmp/setup_key              # 管理密码首设密钥
chmod -R 600 secrets/*; chmod 700 secrets
chown -R 1000:1000 data logs

# 2. .env 包含首设密钥，保持 600 权限；上游 API Key 走管理界面
cat > .env <<EOF
ADMIN_SETUP_KEY=$(cat /tmp/setup_key)
EOF

# 3. 构建启动
docker compose build --no-cache
docker compose up -d

# 4. Nginx vhost（参考下方配置要点）+ ACME 证书
# 5. 浏览器打开 https://<域名>/admin → 输入 ADMIN_SETUP_KEY + 设置管理密码
#    → 各 MCP 配置卡片填上游 API → 生成客户端 Token
```

### Nginx 配置要点

以下为现有 HTTPS server 内的鉴权与 Grok 路由示例；另需按路径表配置 Amap/Zotero 和管理页。Nginx 配置由部署环境管理，不随 compose 自动更新。

```nginx
# 每个 MCP 一个 location（新增 MCP = 复制一块）
location /grok/ {
    auth_request /_mcp_verify;
    set $mcp_acl_path "/grok";          # 授权资源名（防伪造）
    proxy_http_version 1.1;
    proxy_set_header Connection "";
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    auth_request_set $auth_token_id $upstream_http_x_auth_token_id;
    proxy_set_header X-Authenticated-Token-Id $auth_token_id;
    proxy_set_header Authorization "";   # 鉴权后不向下游透传 Token
    proxy_buffering off;                 # SSE 流式必需
    proxy_read_timeout 3600s;            # 长任务
    proxy_pass http://127.0.0.1:8321/;   # 尾斜杠剥前缀
}

location = /_mcp_verify {
    internal;
    proxy_pass http://127.0.0.1:8330/verify;
    proxy_pass_request_body off;
    proxy_set_header Content-Length "";
    proxy_set_header Authorization $http_authorization;
    proxy_set_header X-MCP-Path $mcp_acl_path;
    proxy_connect_timeout 2s;
    proxy_read_timeout 5s;
}
```

从旧版升级时，删除指向 8322 的两段代理，改用下面 4 条 location，明确关闭 `/codex`、`/codex-remote` 及其全部子路径，防止旧请求落入其他处理逻辑。新部署也建议保留这些 404 规则；它们不启动历史 CodexMCP 服务。

```nginx
location = /codex { return 404; }
location ^~ /codex/ { return 404; }
location = /codex-remote { return 404; }
location ^~ /codex-remote/ { return 404; }
```

修改实际 Nginx 配置后，先检查配置，再按部署环境的方式重载；仅更新 compose 不会关闭既有反代入口。

## 客户端接入

接入前先在管理界面（`/admin` → 新建 Token）生成 Token，勾选该客户端需要的路径权限。以下按客户端逐条给出配置。

### Claude Code（每条 MCP 一个命令）

```bash
# 搜索（mcp-grok）
claude mcp add --transport http mcp-grok "https://<域名>/grok/mcp" \
  --header "Authorization: Bearer <token>" --scope user

# 验证：mcp-grok 应显示 Connected；其他 MCP 按路径表逐条添加
claude mcp list
```

### Codex CLI（Token 走环境变量，避免明文进配置文件）

```bash
echo 'export MCP_TOKEN=<token>' >> ~/.bashrc && source ~/.bashrc
codex mcp add mcp-grok --url "https://<域名>/grok/mcp" --bearer-token-env-var MCP_TOKEN
codex mcp list   # 验证
```

### Hermes Agent（`~/.hermes/config.yaml` 的 `mcp_servers` 段）

每个 MCP 一个条目；**有 `url` 字段即 HTTP 型**（stdio 型才写 `command`）：

```yaml
mcp_servers:
  mcp-grok:
    url: "https://<域名>/grok/mcp"
    headers:
      Authorization: "Bearer <token>"
    timeout: 180
  mcp-amap:
    url: "https://<域名>/amap/mcp"
    headers:
      Authorization: "Bearer <token>"
    timeout: 180
  mcp-zotero:
    url: "https://<域名>/zotero/mcp"
    headers:
      Authorization: "Bearer <token>"
    timeout: 180
```

改完重启生效：`systemctl --user restart hermes-gateway`（Docker 部署则重启对应容器）。
迁移提示：原来 stdio 型条目（`command: uvx ...` 形态）直接换成上面的 url + headers 写法即可，上游 API Key 不再写在 Hermes 配置里，集中到管理界面维护。

### Gemini CLI（`~/.gemini/settings.json`）

```json
{ "mcpServers": {
    "mcp-grok": {
      "httpUrl": "https://<域名>/grok/mcp",
      "headers": { "Authorization": "Bearer <token>" } } } }
```

### Cursor / Cherry Studio / ChatBox 等 GUI 客户端

设置 → MCP → 添加服务器 → 类型选 **Streamable HTTP** → URL 填端点地址，请求头加 `Authorization: Bearer <token>`。

### Python 代码集成（官方 SDK）

```python
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

headers = {"Authorization": "Bearer <token>"}

async with streamablehttp_client("https://<域名>/grok/mcp", headers=headers) as (r, w, _):
    async with ClientSession(r, w) as s:
        await s.initialize()
        result = await s.call_tool("web_search", {"query": "..."})
```

Token 格式 `mcp_v2_<id>_<secret>`，仅创建时展示一次。建议一机一 Token；吊销即时生效。

## 新增一个 MCP

1. 写 Dockerfile（或用现成镜像），绑 `127.0.0.1:83XX`，加入 compose（独立网络）
2. Nginx 加一个 `location /NNNN/` 块（复制现有块，改前缀/端口/ACL 资源名）
3. `mcp-admin/app.py` 的 `MCP_CATALOG` 加一条（管理页即出现配置卡片）
4. Token 勾选新路径即授权

## 历史参考：CodexMCP（已下线，当前不部署）

2026-10-19 起，当前 compose、管理 catalog 和有效网关路由均不再包含 CodexMCP。`codexmcp/` 保留历史构建源码，旧数据、镜像与凭据由部署环境按需保留；仓库不会提供运行数据。以下仅记录原设计，不能作为当前接入步骤。恢复此服务需要重新集成 compose、管理 catalog 和 Nginx，并单独验证。

### 原 provider 降级设计

历史版本使用 `CODEX_PROVIDER_ORDER` 控制 ChatGPT 登录与第三方 API 的尝试顺序；在额度或认证失败时尝试其他 provider，跨 provider 不续会话。这些能力不属于当前四容器部署。

### 原远程完整项目审查设计

原 `/codex-remote/` 与 `/codex/` 共用 CodexMCP 容器及路径权限：客户端上传完整项目快照，再通过异步审查工具发起、轮询、继续或结束审查。当前这些入口均应返回 404，旧客户端下载和上传命令不再可用。

历史实现包含上传归属校验、路径/符号链接/解压大小检查、workspace TTL，以及 `codex_project_review`、`codex_review_status`、`codex_project_continue`、`codex_project_finalize` 生命周期工具；保留此说明用于阅读源码和评估将来的恢复工作。

## 零 fork 接入模式（amap / zotero 同款）

上游本身就是官方/社区 Python 包、且带 streamable-http 能力时，**不需要 fork**：

```
Dockerfile:  uv pip install 钉版本的 PyPI 包（连同验证过的 mcp 大版本一起钉）
wrapper.py:  读 /app/data/config.json（白名单键直赋 env）→ import 包 → 起 streamable-http
compose:     端口 127.0.0.1 + 独立网络 + data/<mcp>:ro 只读挂载（写者唯一 = mcp-admin）+ MCP_ALLOWED_HOSTS 放行反代域名
Nginx:       复制一个 location 块（rewrite 显式收敛到规范端点：mcp 1.15+ 与 2.x 规范端点均为无斜杠 /mcp）
```

两代 mcp SDK 的启动差异（2026-11-06 升级后现状）：

| | mcp 1.x（amap，1.15.0） | mcp 2.x（zotero，2.3.0） |
|---|---|---|
| 实例类 | `FastMCP` | `MCPServer` |
| 监听设置 | 覆盖 `mcp.settings.host/port` | `run(host=, port=)` kwargs |
| Host 防护 | `mcp.settings.transport_security = TransportSecuritySettings(...)`（settings 字段，run() 不收该 kwarg） | `run(transport_security=...)` kwargs |
| 依赖陷阱 | amap-mcp-server 元数据硬钉 `mcp==1.8.1`，须先装本体再 `--upgrade` 覆盖到 1.15.0（1.8.1 初始化竞态炸 task group 不自愈 = 2026-11-04 500 故障根因，上游 #1101/#1110 修复） | 无 |

注意：这类包多在 **import/启动时固化凭据**，管理页改 Key 后需重启对应容器（卡片上有提示）。wrapper 对 config.json 做白名单键注入 + 损坏即拒绝启动（防假健康）。

## 升级与回滚

镜像 tag 制度：每次构建打 `:vN`，旧 tag 不删。fork 升级 = 改 Dockerfile 里的 commit SHA；PyPI 包升级 = 改钉的版本号 → `build --no-cache` → `up -d`；回滚 = compose 里 image 改回旧 tag。

## 安全设计清单

- Token 库只存 HMAC-SHA256 摘要（pepper 独立 0600 文件），恒定时间比较，抗时序探测
- 授权资源名由 Nginx internal 子请求注入，客户端伪造 `X-MCP-Path` 无效
- tokens.json 原子写（tmp + fsync + os.replace），单 Uvicorn worker 单写者
- 管理面：bcrypt 密码 + setup key 首设防抢注 + session 存 SID 的 HMAC + CSRF（自定义头 + Origin 校验）+ 登录失败退避 + Nginx 分档限速；secret 输入框 `type=password`
- 上游 Key 落 data/ 卷内 0600 文件，`.env` 不保存上游 Key；其中的首设密钥同样需要保密
- MCP 容器对 data/ 只读挂载（配置写者唯一 = mcp-admin）；wrapper 白名单键注入 env，config.json 失陷也无法注入任意环境变量
- fail-closed：鉴权服务不可达 → 全部请求拒绝；wrapper 配置损坏 → 拒绝启动（而非带病假健康）

## License

MIT
