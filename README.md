# AgentPier — Turn Skills into APIs.

**English** · [简体中文](README.zh-CN.md)

Build a Skill in Codex and give it an HTTP endpoint. Call it from your app, run it on a schedule, or try it in the dashboard.

1. **Publish and deploy.** Upload your Skill to Langfuse over MCP. Pin a version to a task and save its endpoint and token. Publishing a new version leaves existing tasks unchanged.
2. **Run and trace.** Send a request to `POST /tasks/{task_id}/run`. Temporal schedules the work. Choose Pi to run a Qwen model on Alibaba Cloud Model Studio (Bailian). Open the Langfuse trace to see which version ran.
3. **Evaluate and upgrade.** Enable automatic scoring to chart verified scores over time. Save representative examples to a dataset, run two versions on the same inputs, and submit the candidate for review.

One Docker Compose service runs the dashboard, Temporal, and Pi. The dashboard opens in English. Choose **中文** in the top right to switch to Simplified Chinese. Your browser remembers the selection.

[Quick start](#quick-start) · [Workflow](#workflow) · [Compare versions](#compare-versions) · [Apache-2.0](LICENSE) · [0.1.1](CHANGELOG.md)

![Dashboard showing run volume, frequently used tasks, trigger types, and the version used for each run](docs/images/overview-en.png)

> These screenshots use synthetic data. The scores illustrate how to read the charts.

## Workflow

```mermaid
flowchart TD
    A["Build a Skill in Codex"] --> B["Upload via MCP to Langfuse"]
    B --> C["Pin a Skill version and deploy a task"]
    C --> D["Trigger via API, schedule, or dashboard"]
    D --> E["Temporal schedules · Pi calls Qwen on Bailian"]
    E --> F["Langfuse Trace records the version used"]
    F --> G["Run an evaluation · Read back Scores · Plot trends"]
    G --> H["Save examples to a Dataset"]
    H --> I["Test the baseline and candidate on the same examples"]
    I --> J["Submit for release review"]
```

| Goal | Where to start |
| --- | --- |
| Keep a task on an older version | In the **Skill library**, select a specific version. Each task pins its Langfuse version number and content digest. |
| Run a model | Configure Bailian, approve the inputs and call budget, then select Pi in **Tasks**. All three triggers share the budget. Tasks can also use built-in Q&A or URL parsing. |
| Investigate a wrong answer | In **Evaluation settings**, link a task to reference answers and scoring rules. Select a verified score in **Score trends** to inspect the run and its trace. |
| Decide whether to upgrade | Save examples to a **Dataset**. Run a **Comparison** and inspect individual improvements and regressions before submitting for **Release review**. |

## Quick start

**You can open the dashboard without API keys.** A fresh instance has no hosted Skills or scores. Connect your own Langfuse project to publish Skills and read scores. External inference also requires a model provider key.

With Docker and Compose v2, save [compose.yaml](compose.yaml) in an empty directory and run the command below there. If you cloned the repository, run it at the repository root.

```sh
docker compose up -d
```

Compose pulls the [v0.1.1 image](https://github.com/xujx1/AgentPier/pkgs/container/agentpier) from GHCR. It includes Temporal, Pi, and a small SmolLM2 model. The image targets Linux amd64. On ARM hosts, enable amd64 emulation.

Once `docker compose ps` shows **healthy**, open the [dashboard](http://127.0.0.1:18787/). Use `docker compose stop` to keep your runtime and vault volumes.

> **Keep the demo port private.** The dashboard requires no login. Any process that can reach the port can manage tasks, read inputs, and use configured services. Do not forward the port to a shared network.

<details>
<summary>Optional developer setup and source build</summary>

Clone the repository for MCP, configuration scripts, or development. The scripts use Python 3.11+. Building the image locally also requires pip, Node.js 22+, npm, curl, tar, and shasum.

```sh
git clone https://github.com/xujx1/AgentPier.git
cd AgentPier
sh scripts/prepare-runtime.sh
docker compose -f compose.yaml -f compose.build.yaml up -d --build
```

The preparation script verifies the model and Temporal CLI against pinned digests. If downloads are restricted, place the verified GGUF at `.local/engine/assets/smol.gguf` and the extracted Linux amd64 CLI at `.local/engine/assets/temporal` before running the script. Python and Node packages still come from their registries.

</details>

## Connect Langfuse and Bailian

To host and deploy Skills, clone the repository, install Python 3.11+ and the Langfuse CLI on the host and create a dedicated Langfuse project with Skills support. Generate a key pair in the project settings. Keep the keys in your deployment environment, out of Skill bundles, source files, images, and Git.

| Variable | Value |
| --- | --- |
| `AGENTPIER_LF_URL` | Langfuse HTTPS origin without a path or trailing slash |
| `AGENTPIER_LF_PROJECT` | ID of the single project returned by the CLI |
| `AGENTPIER_LF_PUBLIC`, `AGENTPIER_LF_SECRET` | Public and secret keys for that project |
| `AGENTPIER_PI_URL`, `AGENTPIER_PI_KEY` | Optional Bailian endpoint and key. Provide both to use `qwen4-35b-a3b`. Example endpoint `https://dashscope.aliyuncs.com/compatible-mode/v1` |

With the service running, paste the following block into Bash from the repository root. Enter values at the prompts to keep them out of shell history. Press Enter at the Bailian URL prompt to configure only Langfuse. The variables go out of scope when the subshell exits.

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

The setup tool verifies your Langfuse project and stores the configuration in a separate encrypted volume. It does not upload a Skill or call a model. No Sites credentials are required. Check the remote catalog in the Skill library. Each workspace binds to one project. Use fresh volumes to switch projects, and keep development telemetry credentials separate from runtime credentials.

## Deploy your first Skill

Try the included `examples/atlas-answer` Skill. Check the project MCP configuration in Codex and review the directory first. The upload sends the entire bundle to your Langfuse project. Remove credentials and any files you cannot share.

Ask Codex to publish the example. If version `1.0.0` already exists, inspect the catalog and choose a new version.

> Use the agentpier MCP tool `upload_skill` to upload `examples/atlas-answer` as version `1.0.0`.

1. **Upload.** The tool accepts a directory or Markdown file and a semantic version. You can also upload manually from the dashboard’s MCP page.
2. **Deploy.** In the Skill library, open a version, inspect its files, and create a task. **Save the task token immediately. It is shown only once.** Standard Q&A uses the built-in model. Skills that declare `fields` only parse URLs. For Pi, approve the allowed inputs and total number of calls first.
3. **Trigger.** Open the task for an API example or run it manually. Set a nonzero interval to enable scheduled runs.
4. **Score.** In Evaluation settings, select the task, pinned version, and dataset snapshot. Enable scoring before starting new runs. If a score write has an uncertain outcome, read it back before deciding whether to resubmit it. You can retry scoring without rerunning the model.
5. **Upgrade.** Create a separate task for the new version. After validation, an administrator can switch callers and disable the old schedule. Keep the old task and token for rollback. AgentPier never redirects traffic automatically.

## Compare versions

A run can finish successfully and still give the wrong answer. The dashboard reads Scores back from Langfuse and plots only verified values. The live chart aggregates scores by day. The experiment view shows each example separately.

![Score trends for a pinned Skill version with drill-down to individual examples](docs/images/scores-en.png)

Select examples on the scoring page, check their reference answers, and mark critical cases before sending them to Langfuse. Run the baseline and candidate against the same Dataset. Each experiment batch needs its own approval and call budget. The experiment sends model details and samples to external services.

![Baseline and candidate hit rates, verified score counts, and side-by-side outputs for each example](docs/images/experiment-en.png)

A candidate qualifies for review when all runs finish successfully, all scores are present, the hit rate is at least 80% and matches or beats the baseline, and no critical example regresses.

**Review records a decision only.** It leaves production labels and running tasks unchanged. Independent review requires a trusted private gateway and a separate reviewer identity. See the [evaluation guide](docs/pi/operations.md) for details.

## Run the checks

```sh
python3 -m unittest discover -s tests
docker compose exec -T pier python - < tests/pipeline_container.py
```

- **Process recovery.** Run `sh tests/supervision.sh "$(docker compose images -q pier)"` to verify that Temporal and the model process restart after an exit. The test uses an isolated container with networking disabled and leaves your running instance alone.
- **Mobile UI.** Run `node tests/review_ui.cjs` with Chrome and Playwright Core installed. Set `PIER_PLAYWRIGHT` to the module’s absolute path if needed. The test uses in-memory endpoints.
- **Live evaluations.** These require separate authorization, data, and a call budget. The checks above do not run them.

[Private gateway](docs/workbench/platform.md) · [Security](SECURITY.md) · [Contributing](CONTRIBUTING.md) · [Third-party components](THIRD_PARTY.md)
