# AgentPier — Turn Skills into APIs.

[English](README.md) · **简体中文**

工作台默认使用英文。点击右上角的 **中文** 或 **English** 切换语言，当前浏览器会记住选择。

把在 Codex 里写好的 Skill 部署成一个 HTTP API。应用可以直接调用它，你也可以设置定时任务，或在工作台手动运行。

1. **发布与部署**　通过 MCP 将 Skill 上传到 Langfuse，选定版本创建任务，获得调用地址和凭据。发布新版不会影响已有任务。
2. **运行与追踪**　用 `POST /tasks/{task_id}/run` 触发任务。Temporal 负责调度，启用 Pi 后可调用百炼模型。打开 Langfuse Trace，查看这次运行用了哪个版本。
3. **评测与升级**　开启自动评分后，工作台会从 Langfuse 读回分数，绘制趋势折线图。将代表性样本加入数据集，用同一组样本对比新旧版本，再将候选版本提交审核。

一个 Docker 服务即可自托管工作台、Temporal 和 Pi。

[快速启动](#快速启动) · [完整流程](#从开发到审核) · [评分与实验](#如何判断新版值得发布) · [Apache-2.0](LICENSE) · [0.1.1](CHANGELOG.md)

![工作台显示执行趋势、常用任务、三种触发方式与每次运行的实际版本](docs/images/overview.png)

> 本页截图来自 AgentPier 工作台，使用合成示例数据。图中的命中率仅用于说明如何读图。

## 从开发到审核

```mermaid
flowchart TD
    A["Codex 开发 Skill"] --> B["MCP 上传 · Langfuse 托管版本"]
    B --> C["选择版本并部署任务"]
    C --> D["API 调用 / 定时触发 / 手动运行"]
    D --> E["Temporal 调度 → Pi 执行 → 百炼模型"]
    E --> F["Langfuse Trace · 追踪实际执行版本"]
    F --> G["Eval 自动评分 → Scores 回读 → 趋势折线图"]
    G --> H["沉淀样本为 Dataset"]
    H --> I["基线与候选版本运行同一组样本"]
    I --> J["发布审核"]
```

| 想做什么 | 在哪里操作 |
| --- | --- |
| 让已有任务继续用旧版 | 在 **Skill 版本库** 选择明确版本部署。任务固定 Langfuse 编号和内容摘要，发布新版不会改变它。 |
| 用模型跑一次 | 配置百炼，授权样本和调用次数，在 **任务管理** 选 Pi。三种触发共享额度。未选择 Pi 的任务可走内置问答或 URL 解析。 |
| 找到答错的样本 | 在 **评估设置** 绑定任务、参考答案和规则。打开 **评分趋势**，点选已核验的分数，回查实际运行和 Trace。 |
| 判断能否升级 | 将样本沉淀为 **数据集**，运行 **对照实验**，逐条查看提升与退化，符合条件后提交 **发布审核**。 |

## 快速启动

**打开工作台不需要 Langfuse 密钥。** 空实例没有托管版本或评分。要上传 Skill、运行外部模型和回读云端评分，请配置自己的项目。

安装 Docker 和 Compose v2 后，将 [compose.yaml](compose.yaml) 保存到空目录，在该目录执行以下命令。如果已克隆仓库，在项目根目录执行即可。

```sh
docker compose up -d
```

Compose 会从 GHCR 匿名拉取 [v0.1.1 镜像](https://github.com/xujx1/AgentPier/pkgs/container/agentpier)，其中已包含 Temporal、Pi 和 SmolLM2 轻量模型。镜像适用于 Linux amd64，ARM 设备需启用 amd64 模拟支持。

当 `docker compose ps` 显示 **healthy** 后，打开[管理工作台](http://127.0.0.1:18787/)。执行 `docker compose stop` 可停止服务并保留 runtime 和 vault 两个数据卷。

> **请勿转发演示端口。** 默认工作台免登录，能访问该端口的进程可以管理任务、读取输入并使用已配置的服务。请保持默认的回环地址绑定。

<details>
<summary>可选开发环境与源码构建</summary>

使用 MCP、配置脚本或参与开发需克隆仓库。脚本需要 Python 3.11+。自行构建镜像还需安装 pip、Node.js 22+、npm、curl、tar 和 shasum。

```sh
git clone https://github.com/xujx1/AgentPier.git
cd AgentPier
sh scripts/prepare-runtime.sh
docker compose -f compose.yaml -f compose.build.yaml up -d --build
```

准备脚本会核验模型和 Temporal CLI 的文件摘要。若下载受限，可提前将对应的 GGUF 文件和解压后的 Linux amd64 Temporal CLI 分别放到 `.local/engine/assets/smol.gguf` 和 `.local/engine/assets/temporal`。脚本仍会从软件仓库下载安装 Python 和 Node 依赖。

</details>

## 配置产品项目

空实例可启动控制台。要托管和部署 Skill，请克隆仓库，安装 Python 3.11+ 和 Langfuse CLI，并准备支持 Skills 的独立 Langfuse 项目。在你的 Langfuse 项目设置中创建一对 API Keys。Public Key 和 Secret Key 只配置在部署环境。请勿把它们放入 Skill、源码、镜像或 Git。

|变量|含义|
|---|---|
|AGENTPIER_LF_URL|Langfuse 的 HTTPS 根地址，不含路径和尾斜杠|
|AGENTPIER_LF_PROJECT|项目 ID，必须与 CLI 查询到的唯一项目匹配|
|AGENTPIER_LF_PUBLIC、AGENTPIER_LF_SECRET|同一产品项目的公钥和密钥|
|AGENTPIER_PI_URL、AGENTPIER_PI_KEY|可选，百炼兼容接口和密钥需一起提供。例如 `https://dashscope.aliyuncs.com/compatible-mode/v1`，当前模型为 `qwen4-35b-a3b`|

如果使用 Bash，可在启动服务后通过下面的交互提示输入。输入值不会进入命令历史，子进程退出后变量随之清除。配置工具会核对 Langfuse 项目。默认只配置 Langfuse，可按提示选配百炼。

```bash
(
  set +x
  set -e
  read -rp 'Langfuse HTTPS origin: ' AGENTPIER_LF_URL
  read -rp 'Project ID: ' AGENTPIER_LF_PROJECT
  read -rsp 'Public key: ' AGENTPIER_LF_PUBLIC; echo
  read -rsp 'Secret key: ' AGENTPIER_LF_SECRET; echo
  export AGENTPIER_LF_URL AGENTPIER_LF_PROJECT AGENTPIER_LF_PUBLIC AGENTPIER_LF_SECRET
  unset AGENTPIER_PI_KEY AGENTPIER_PI_URL
  read -rp 'Bailian compatible API URL (Enter to skip): ' AGENTPIER_PI_URL
  if [ -n "$AGENTPIER_PI_URL" ]; then
    read -rsp 'Bailian API key: ' AGENTPIER_PI_KEY; echo
    export AGENTPIER_PI_URL AGENTPIER_PI_KEY
  fi
  python3 scripts/chain.py --configure
  python3 scripts/chain.py --status
)
```

服务会把配置保存在独立的加密卷中。命令不会触发模型或上传 Skill，不需要 Sites 凭据。配置成功后在版本库检查云端目录。一个工作空间绑定一个产品项目，切换项目应使用新卷。不要将研发观测身份用于产品执行。

## 从开发到送审

首次验证可用仓库中的 `examples/atlas-answer`。确认可以将示例发送到自己的 Langfuse 项目后，在 Codex 中请求「调用 agentpier 的 upload_skill 上传 examples/atlas-answer，版本 1.0.0」。若该版本已存在，请先检查目录再选择新版本。

1. 在 Codex 中确认项目级 MCP 配置，使用 agentpier 的 upload_skill 发送获准的目录或 Markdown，指定语义版本。整个包都会外发，先剔除凭据和不允许外发的文件。也可以在工作台的 MCP 接入页手动上传。
2. 在 Skill 版本库选择具体版本，进入版本信息，核对文件、部署并保存一次性显示的任务调用凭据。普通问答使用内置模型。声明 fields 的 Skill 仅解析 URL。外部 Pi 任务需要先录入允许的样本并确认总额度。
3. 任务详情提供 API 示例和手动入口。配置非零间隔启用定时。发布新版后，已有任务保持原版。升级时为新版本新建任务，验证通过后再由管理员安排调用方切换和旧定时停用。回退需要保留旧任务及其凭据。系统不自动切流。
4. 评估设置中按具体版本和样本快照启用评分。线上趋势按日聚合，实验趋势逐条展示。未核验的分数不计入。若评分写入结果不明确，可以先回读再确认补送，不重复执行模型。
5. 参考[评测操作指南](docs/pi/operations.md)核对实验方案。两版实验按批次单独授权，模型和样本都会发往外部。审核记录只表示复核结论，绝不自动切换生产标签。独立复核需要可信私有网关和专属复核身份。

## 如何判断新版值得发布

**运行成功和回答正确是两件事。** 先在评估设置中选定数据集快照和任务，启用自动评分，再启动新运行。线上图按日汇总，实验图逐条展示。只有回读并核验通过的 Scores 才进入折线图。

![Langfuse 评分趋势与固定版本任务，点击分数可回看样本](docs/images/scores.png)

在评分页选择「沉淀样本」，核对参考答案和关键样本后再发送到 Langfuse。用同一个 Dataset 分别运行基线版和候选版。实验需要单独授权调用预算。

![两版命中率、评分回读数量和逐条输出对比](docs/images/experiment.png)

全部执行成功、评分齐全、候选命中率至少 80%、不低于基线且关键样本无退化，才可送审。**送审不会修改生产标签，也不会切换现有任务。** 详细步骤见[评测操作指南](docs/pi/operations.md)。

## 自检

```sh
python3 -m unittest discover -s tests
docker compose exec -T pier python - < tests/pipeline_container.py
```

使用 `sh tests/supervision.sh "$(docker compose images -q pier)"` 可在独立断网容器内验证 Temporal 和模型进程退出后的自动重启。该测试不连接已部署实例。私有工作空间部署见[网关配置](docs/workbench/platform.md)。

移动端交互测试为 `node tests/review_ui.cjs`，需要 Chrome 和 Playwright Core。可用 PIER_PLAYWRIGHT 指定模块的绝对路径。测试使用内存接口，不读写线上项目。真实业务评估需要独立权限、数据和额度，不属于上述自检。

[安全说明](SECURITY.md) · [参与贡献](CONTRIBUTING.md) · [第三方组件](THIRD_PARTY.md)
