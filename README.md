# AgentPier

AgentPier 把 Codex 中开发的 Skill 发布到 Langfuse，按指定版本部署任务，支持 API、手动和定时触发。单个 Docker 服务包含控制台、Temporal 开发服务、执行节点和 Pi。评测中心从 Langfuse 回读评分，按版本对比实验结果。

**0.1.0** · [Apache-2.0](LICENSE) · [版本记录](CHANGELOG.md) · [第三方组件](THIRD_PARTY.md) · [安全说明](SECURITY.md) · [参与贡献](CONTRIBUTING.md)

开发 Skill → MCP 上传 → Langfuse 选版 → 部署任务 → 调度与执行 → 评分趋势 → 多版本实验 → 复核

适合在独立环境中开发和验证 Skill。Docker 默认采用 Temporal 开发服务，团队环境需要另行配置身份网关。源码不附带模型权重或外部服务凭据。

## 首次启动

准备本机 Docker Compose v2、Python 3.11+（含 pip）、Node.js 22+ 和 npm、curl、tar、shasum。镜像目标为 Linux amd64，其他架构需要相应的容器运行支持。首次准备会从公开软件仓库下载依赖、Temporal CLI 和 SmolLM2 模型，请先核对各自使用条件。命令在项目根目录执行。

```sh
git clone https://github.com/xujx1/AgentPier.git
cd AgentPier
sh scripts/prepare-runtime.sh
docker compose build pier
sh AgentPier-Docker.command --no-open
```

若访问模型或 Temporal 下载地址受限，可在运行准备脚本之前，把对应的 SmolLM2 GGUF 和解压后的 Linux amd64 Temporal CLI 分别放到 `.local/engine/assets/smol.gguf` 和 `.local/engine/assets/temporal`。版本、来源和 SHA-256 见 `scripts/prepare-runtime.sh`。脚本仍会验证两个文件，并从软件仓库安装 Python 和 Node 依赖。校验失败时请核对来源与版本。

打开 [管理工作台](http://127.0.0.1:18787/)。此后 macOS 可双击 AgentPier-Docker.command。默认回环演示免登录，本机能访问端口的进程可以管理任务、读取输入和使用已配置的外部服务。请勿向共享网络转发演示端口。停止服务用 `docker compose stop pier`，保留 runtime 和 vault 两个卷。

## 配置产品项目

空实例可启动控制台。要托管和部署 Skill，需要支持 Skills 的独立 Langfuse 项目和本机 Langfuse CLI。使用机密管理器向当前维护进程注入以下变量，不在命令行、代码、镜像或仓库内写入值。

|变量|含义|
|---|---|
|AGENTPIER_LF_URL|Langfuse 的 HTTPS 根地址，不含路径和尾斜杠|
|AGENTPIER_LF_PROJECT|项目 ID，必须与 CLI 查询到的唯一项目匹配|
|AGENTPIER_LF_PUBLIC、AGENTPIER_LF_SECRET|同一产品项目的公钥和密钥|
|AGENTPIER_PI_URL、AGENTPIER_PI_KEY|可选，百炼兼容接口与密钥，需一起提供，使用 qwen4-35b-a3b|

```sh
python3 scripts/chain.py --configure
python3 scripts/chain.py --status
```

服务会把配置保存在独立的加密卷中。命令不会触发模型或上传 Skill，不需要 Sites 凭据。配置成功后在版本库检查云端目录。一个工作空间绑定一个产品项目，切换项目应使用新卷。不要将研发观测身份用于产品执行。

## 从开发到送审

首次验证可用仓库中的 `examples/atlas-answer`。确认可以将示例发送到自己的 Langfuse 项目后，在 Codex 中请求「调用 agentpier 的 upload_skill 上传 examples/atlas-answer，版本 1.0.0」。若该版本已存在，请先检查目录再选择新版本。

1. 在 Codex 中确认项目级 MCP 配置，使用 agentpier 的 upload_skill 发送获准的目录或 Markdown，指定语义版本。整个包都会外发，先剔除凭据和不允许外发的文件。也可以在工作台的 MCP 接入页手动上传。
2. 在 Skill 版本库选择具体版本，进入版本信息，核对文件、部署并保存一次性显示的任务调用凭据。普通问答使用内置模型。声明 fields 的 Skill 仅解析 URL。外部 Pi 任务需要先录入允许的样本并确认总额度。
3. 任务详情提供 API 示例和手动入口。配置非零间隔启用定时。发布新版后，已有任务保持原版。升级时为新版本新建任务，验证通过后再由管理员安排调用方切换和旧定时停用。回退需要保留旧任务及其凭据。系统不自动切流。
4. 评估设置中按具体版本和样本快照启用评分。线上趋势按日聚合，实验趋势逐条展示。未核验的分数不计入。若评分写入结果不明确，可以先回读再确认补送，不重复执行模型。
5. 参考[评测操作指南](docs/pi/operations.md)核对实验方案。两版实验按批次单独授权，模型和样本都会发往外部。审核记录只表示复核结论，绝不自动切换生产标签。独立复核需要可信私有网关和专属复核身份。

## 自检

```sh
python3 -m unittest discover -s tests
docker compose exec -T pier python - < tests/pipeline_container.py
```

使用 `sh tests/supervision.sh agentpier-runtime:local` 可在独立断网容器内验证 Temporal 和模型进程退出后的自动重启。该测试不连接已部署实例。私有工作空间部署见[网关配置](docs/workbench/platform.md)。

移动端交互测试为 `node tests/review_ui.cjs`，需要 Chrome 和 Playwright Core。可用 PIER_PLAYWRIGHT 指定模块的绝对路径。测试使用内存接口，不读写线上项目。真实业务评估需要独立权限、数据和额度，不属于上述自检。
