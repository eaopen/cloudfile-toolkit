# CloudFile 文件 MCP 与 Skill

在 Toolkit 根目录执行（Python 3.11+）：

```sh
python3 -m venv .venv
.venv/bin/pip install .
mkdir -p ~/.agents/skills/cloudfile-files
cp -R .venv/share/cloudfile-mcp/skills/cloudfile-files/. ~/.agents/skills/cloudfile-files/
```

一个进程连接一个 Hub。将 CLOUDFILE_URL 设为用户可达的 HTTPS 基址（保留部署前缀）；本机测试允许 loopback HTTP。Hub 需提供 V2 search、authorization/v1/directory-entries、protection/v2/status 和返回 oid 的原生路径下载接口。搜索依赖实例的 Meilisearch；读取原件独立于搜索。文件服务分域时设置 CLOUDFILE_DOWNLOAD_ORIGIN 为受信任文件服务源站。

### 新版 Hub 直连（推荐）

实例在 `seahub_settings.py` 启用 `CF_ENABLE_FILE_MCP = True` 并安装本包 0.2.0 或 0.2.1 后，远程客户端连接 `<Hub 基址>/mcp`，使用个人 Hub API Token 作为 Bearer。四个工具与本地适配器使用同一工具定义。新部署可直接选用这个入口，原实例不需要额外的凭据映射文件。联邦目录仅用于发现实例。

### 个人客户端

使用 MCP 客户端的 stdio 配置，command 填安装后的绝对路径 `.venv/bin/cloudfile-mcp`，通过客户端的环境或密钥管理注入 CLOUDFILE_URL 和该用户的 CLOUDFILE_USER_TOKEN（Hub API Token）。每个实例使用单独连接名。

### 旧版 Hub 的独立远程适配器

设置 CLOUDFILE_URL 和 CLOUDFILE_MCP_BINDINGS，运行 `.venv/bin/cloudfile-mcp --http --port 8765`。bindings 是只对服务账号可读的 JSON 文件，内容形如 `{"<MCP 密钥的 SHA-256 小写十六进制摘要>":"<该用户的 Hub API Token>"}`。为每个身份独立生成高熵随机 MCP 密钥，单独交付用户。文件每请求重读，移除条目即可停用；轮换时原子替换文件。只使用个人 Hub 凭据。HTTP 模式忽略 CLOUDFILE_USER_TOKEN。

客户端用 Streamable HTTP 连接 /mcp，通过 Authorization: Bearer 发送该实例的 MCP 密钥。服务监听 loopback。实例对外提供端点时使用 HTTPS 反向代理，向上游发送 Host: 127.0.0.1:8765；示例面向原生 MCP 客户端。支持预配置 Bearer 的客户端可直连，首版未提供交互式 OAuth 注册。联邦目录是可选的发现入口。

### 首次使用

从实例网盘取得资料库 UUID，使用自己的可读路径。search_files 用同一组参数和游标翻页；list_directory 用 next_offset 翻页；get_status 返回对象版本、直接/继承定版与当前文件链接。read_version 仅在当前原生文件和下载票据均匹配给定 object_id 时读取，换版返回 VERSION_CHANGED。open_url 是当前路径入口，引用应同时保存实例、库、路径和 object_id。

支持 UTF-8 文本、Markdown、CSV、JSON、日志以及 EML/MSG 邮件正文和附件名称。单次下载上限 4 MiB，正文最多返回 32,000 字符，附件最多列出 100 名。未提供附件正文、任意历史快照下载或写入工具。网页原件沿用实例既有的预览能力。仅有子树权限时指定获准子目录；实例拒绝或索引离线会返回工具错误。

在 Toolkit 根目录运行协议回归：

```sh
.venv/bin/python -m unittest discover -s mcp/tests
```

### 同名库与本地连接

在受信任的本地 JSON 文件中绑定端点与凭据名称，例如：

```json
{"directory":{"url":"https://portal.example.org/mcp","token_env":"DIRECTORY_TOKEN"},
 "instances":{"design":{"url":"https://design.example.org/mcp","token_env":"DESIGN_TOKEN"},
              "archive":{"url":"https://archive.example.org/mcp","token_env":"ARCHIVE_TOKEN"}}}
```

使用工具包的 Python 运行 Skill 的 scripts/handoff.py。目录令牌需要目录 MCP 的 audience 和 directory.read，各实例令牌由对应 Hub 签发。端点与本地配置不一致时脚本停止；请核对管理配置。
