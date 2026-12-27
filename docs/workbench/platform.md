# AgentPier 工作空间与私有部署

## 打开工作空间

已有个人实例可直接访问 [工作台](http://127.0.0.1:18787/)。单机启动仍使用 AgentPier-Docker.command。默认只在回环地址免登录。不要将默认模式的端口对外转发。

- 用 ⌘ K 或 Ctrl K 搜索任务、Skill 和运行编号。常用任务在当前浏览器保存，播放按钮先打开参数确认。
- 运行概览按创建时间展示过去 24 小时或 7 天。成功率只计已结束任务，平均耗时包含排队和重试。无上周期基线时不显示变化率。首页展示最近六条，按模板分组时展示最近二十条，运行记录可查最近两百条。
- 「Skill 版本库」和「新建任务」都从当前 Langfuse 项目取目录。点卡片进入版本抽屉，点击一行查看固定任务，预览、下载或部署。数字编号是 Langfuse 版本，语义版本来自已确认的编号映射或发布说明。未标注语义版本的云端版本以 LF 编号选择，服务内部使用派生版本号兼容旧任务接口。相同语义版本与已有编号冲突时停止，不覆盖。
- 目录一次读取 50 项，最多 100 页。单个 Skill 每批核实十个历史编号，缺号跳过。发布、改标签或删除版本后刷新目录。云端不可用时无法新选版，既有任务继续使用校验过的快照。点击「运行记录」的版本可核对实际执行编号。删除了云端历史版时，旧运行记录仍保留。
- 发布新版本走「MCP 接入」或 Codex 的 upload_skill。发布会发送包内文本文件到产品 Langfuse 项目，请先确认整包可外发。

## 在受控服务器部署一个工作空间

平台模式复用同一个容器，包含控制台、API、Temporal、Runner 和内置模型。每个 Compose 项目有独立运行卷、凭据卷和产品项目。单实例、单信任域，默认通过网关进入控制台的成员均有管理权限，可以部署、读输入输出及向项目发布。没有内置登录、多租户隔离、成员权限分级或高可用保障。仅面向可信团队，先在网关限制访问。

1. 在受控服务器按根目录 README 准备经过审核的镜像与 Docker Compose。请使用独立项目和新数据卷。不要将工作目录、已有卷或个人凭据打包给其他服务器。
2. 设置下表中的配置。密钥由服务管理员在运行环境独立生成，通过机密管理工具挂载。仅在两份密钥文件都可供容器用户 10001 读取后启动。不得将密钥值写入 Compose、仓库、终端参数或访问日志。

|变量|用途|
|---|---|
|AGENTPIER_PLATFORM_ORIGIN|私有 HTTPS 根地址，例如 `https://pier.example.org`，无尾斜杠或子路径|
|AGENTPIER_GATEWAY_FILE|受保护的网关凭据文件路径，网关与服务端共用，客户端不可读|
|AGENTPIER_PUBLISH_FILE|独立的发布凭据文件路径，发布客户端和服务端共用，仅授权发布|
|AGENTPIER_PORT|服务器回环端口，默认 18787，须与其他实例分开|

两份密钥分别用独立的 32 字节以上安全随机数生成，采用无填充的 URL 安全 Base64 格式，文本长度 32 至 128 字符。更换后同步更新使用方并重新创建容器。

```sh
docker compose -p pier-private -f compose.yaml -f compose.platform.yaml config -q
docker compose -p pier-private -f compose.yaml -f compose.platform.yaml up -d --wait
```

3. 使用已批准的产品项目单独配置 Langfuse。容器内置管理通道从标准输入读取一个 JSON 对象，顶层字段为 `cmd`（值为 `configure`）和 `config`。后者包含 AGENTPIER_LF_URL、AGENTPIER_LF_PROJECT、AGENTPIER_LF_PUBLIC 和 AGENTPIER_LF_SECRET。由密钥管理工具将数据直接送入以下命令的标准输入。凭据加密保存在该实例的卷内。不要使用研发观测项目的密钥。

```sh
docker compose -p pier-private -f compose.yaml -f compose.platform.yaml exec -T pier python -m agentpier.box control
```

4. 在同一受控主机配置已有的 HTTPS 认证网关，转发至服务器回环端口，保留外部 Host（含非默认端口）、Origin 和同源请求头。过滤客户端提供的所有 X-AgentPier-Gateway 和 X-AgentPier-Reviewer 头，再由网关注入约定值。网关必须在注入前执行访问控制。限制请求体和速率，禁用敏感头、请求正文和响应缓存记录。

|网关路径|处理规则|
|---|---|
|工作空间及其资源、管理请求|先通过组织认证和管理组授权，移除组织认证的 Authorization 头和 Cookie，保留 X-AgentPier-Console|
|仅 POST /skills/{name}/{version}|为 MCP 保留专用 Bearer 和 X-Hosting、X-Sha256，移除 X-AgentPier-Console，服务验证发布凭据|
|仅 POST /tasks/{id}/run|保留对应任务的 Bearer，移除 X-AgentPier-Console。按需限制调用来源|
|其余内部接口|不对外开放 Runner、容器管理通道或未授权路由|

5. 远程 Codex 的项目 MCP 启动环境只需要 AGENTPIER_PLATFORM_ORIGIN 和客户端自己的 AGENTPIER_PUBLISH_FILE 路径。使用内部证书时可另设 AGENTPIER_CA_FILE 指向可信 CA 证书。重启 MCP 进程后，`scripts/mcp.sh` 通过 HTTPS 直连该实例。配置缺失、证书异常或发布被拒时不会自动转发到个人实例。浏览器和 API 调用者都使用同一 HTTPS 根地址。任务凭据仅在创建后可复制。

## 可选的独立复核

在上述两份 Compose 文件后追加 `-f compose.reviewer.yaml`。用 AGENTPIER_REVIEW_FILE 指向第三份独立凭据文件，格式和读取权限与网关凭据一致。可信网关应为复核人建立独立会话，剥离客户端传入的认证头后，在该会话所有控制台 API 上同时注入网关头与 X-AgentPier-Reviewer。仅注入网关头代表管理权限，不能用作复核人默认路由。复核身份可读取证据、刷新结果及提交决定，禁止创建任务、发布和运行。该机制依赖外部网关进行身份认证，应用不提供用户目录。

## 验证与回退

- 在项目目录运行 `python3 tests/platform_gateway.py`，使用临时证书、回环 HTTPS 网关和隔离的上游替身，核对跨来源拒绝、发布权限、标准输入输出 MCP 发布和建任务。该测试不接触外部项目。
- 移动端隔离检查见根目录 README。真实模型验证前请单独确认样本和预算。
- 回退时先停用该网关路由，再停止独立项目，保留数据与凭据卷。不要在可转发的地址上启用单机免登录配置。
