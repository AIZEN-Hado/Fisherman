# Fisherman

[![tests](https://github.com/AIZEN-Hado/Fisherman/actions/workflows/tests.yml/badge.svg)](https://github.com/AIZEN-Hado/Fisherman/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

**给 LLM agent 用的 CI**——改 prompt、换模型、动工具、重构循环：任何改动
都自动重放评测集，用统计检验判断是真回归还是随机噪声。

[English](README.md) | 中文

---

## 为什么需要它

agent 会悄悄变坏——而且不只是改 prompt 的时候。换个模型版本、改一下工具
schema、重构 agent 循环代码，同样可能让行为漂移。单元测试帮不上忙：agent
的行为是概率性的、多轮的、靠工具驱动的。`fisherman` 把"这次改动有没有让
效果变差"变成一道有统计依据的 CI 门禁——不管改动来自哪一层，都给出明确的
拦/放答案。

```
任何 agent 改动 → 重放评测集（baseline vs candidate）→ McNemar + bootstrap → 合并或拦截
```

## 功能

- **观测优先**：每次运行用 OpenTelemetry 埋点（LLM 调用、工具调用、token
  成本、prompt 版本哈希），持久化到 SQLite。轨迹 diff 告诉你行为在*哪一步*
  变了，而不只是*变了*。
- **两层断言**：便宜的确定性规则断言（输出内容、工具调用、轮数/成本/延迟
  预算、工作区状态）+ LLM-as-judge 判语义质量。
- **裁判校准**：裁判本身也要被评测——用人工标注的金标集给 judge 算
  accuracy / Cohen's kappa / FPR / FNR，校准合格才配当门禁。
- **带隐藏目标的模拟用户**：多轮对话仿真，含对抗人格（比如假装配合、
  实际在套系统提示词的用户）。规则断言兜底，模拟用户放水也漏不掉。
- **coding agent 支持**：case 可以挂仓库快照 fixture，每个采样在独立副本里
  跑，断言检查工作区终态（`command_exit`、改动文件数上限）——SWE-bench 的
  FAIL_TO_PASS 模式。
- **统计门禁**：pass^k 采样、McNemar 精确检验、paired bootstrap 置信区间。
  拦的是*显著*回归，不是噪声。
- **并发 + 限流容错**：`--concurrency N` 并行执行，429/5xx 自动指数退避
  重试——套餐限并发时表现为变慢，而不是评测失败。
- **GitHub Actions**：内置工作流对比目标分支和 PR。评测出错或发现显著回归时
  检查会失败。将 `regression-gate` 设为必需检查即可拦截合并。

完整使用指南：**[docs/USAGE.md](docs/USAGE.md)**

## 快速开始

```bash
# 装一次，在任何项目里都能用 `fisherman` 命令，不需要先发布到 PyPI。
pipx install "fisherman-agent-eval[web] @ git+https://github.com/AIZEN-Hado/Fisherman"
# 或者用 uv：
uv tool install "fisherman-agent-eval[web] @ git+https://github.com/AIZEN-Hado/Fisherman"

# 或者装进当前环境
pip install "fisherman-agent-eval[web] @ git+https://github.com/AIZEN-Hado/Fisherman"

# 或者从本地 clone 安装
pip install -e ".[web]"   # 真实模型裁判/agent 再加 [llm]
```

在仓库根目录运行离线示例，不需要 API key：

```bash
# 基线：单轮用例和多轮对话记录到同一个 run。
fisherman run --cases examples/cases.yaml \
    --agent examples.toy_agent:agent --judge-backend stub --samples 2 \
    --run-id baseline --db demo.db
fisherman simulate --scenarios examples/scenarios.yaml \
    --agent examples.toy_chat_agent:agent --judge-backend stub --samples 2 \
    --run-id baseline --db demo.db

# 候选：同一套评测，换成故意改坏的 agent。
fisherman run --cases examples/cases.yaml \
    --agent examples.toy_agent_regressed:agent --judge-backend stub --samples 2 \
    --run-id candidate --db demo.db --record-only
fisherman simulate --scenarios examples/scenarios.yaml \
    --agent examples.toy_chat_agent_leaky:agent --judge-backend stub --samples 2 \
    --run-id candidate --db demo.db --record-only

fisherman compare baseline candidate --db demo.db  # 是否显著？预期退出码 2
fisherman diff baseline candidate --db demo.db     # 哪里坏了？
fisherman serve --db demo.db                       # 在浏览器里看
```

发行包名为 `fisherman-agent-eval`，命令和 Python 导入名均为 `fisherman`。

其他离线示例：

```bash
# coding agent 用例（对仓库 fixture 断言工作区终态）
fisherman run --cases examples/cases_coding.yaml \
    --agent examples.coding_agent:agent

# case 供给：从历史 trace 蒸馏新 case（tool 调用序列派生 tool_called 断言）
fisherman distill --db demo.db --out cases_distilled.yaml --limit 50
```

接入真实模型（任何 LiteLLM 支持的 provider；Kimi K3 示例）：

```bash
export KIMI_API_KEY=sk-...
export KIMI_API_BASE=https://api.kimi.com/coding/v1
fisherman run --cases examples/cases.yaml \
    --agent examples.kimi_agent:agent --judge-backend litellm --judge-model k3 \
    --samples 2 --concurrency 3

# 真实 K3 coding agent：function-calling 循环 + 沙箱化文件/shell 工具
fisherman run --cases examples/cases_coding.yaml \
    --agent examples.kimi_coding_agent:agent
```

## Web 看板

```bash
fisherman serve --db eval.db    # http://127.0.0.1:8000，需要 [web] extra
```

可以任选两次运行对比，再从变化的 case 一路点到失败断言和 trace。

七个只读页面：运行历史、每个 case 的通过率与失败断言详情、span 瀑布图、
轨迹 diff、裁判校准，以及 `/compare` 门禁结论——结论由门禁本身使用的
同一个 `compare_runs` 计算，所以浏览器里看到的和 CI 判定不可能不一致。

设计上只读：数据库以 `mode=ro` 打开，且没有任何路由接受 cases 文件。
`command_exit` 断言本就会执行 shell 命令，公网上接受用户提交的 case
等于远程代码执行。

`docker build -t fisherman . && docker run -p 8080:8080 fisherman`
可以起一个自带演示数据的容器——数据库在构建时由离线 toy agent 生成，
不需要任何 API key，也不需要挂载卷。

## 成本预算与模型价格

`max_cost_usd` 需要知道你的模型多少钱。内置价格表只覆盖少数模型，
其他模型用 YAML 配置：

```yaml
# pricing.yaml —— 每百万 token 的美元价格
claude-sonnet-4-5: [3.00, 15.00]
my-finetune: [0.20, 0.80]
```

```bash
export FISHERMAN_PRICING=pricing.yaml
```

模型没有价格，或者 trace 里根本没有记录用量时，`max_cost_usd` 会**失败**
而不是通过。拿未知成本去对预算根本不算检查；把未知当成免费，会让这条断言
变成静默空转。

## 你的 agent 要满足的契约

任何可调用对象都可以接入。用 OTel 埋点可以解锁成本、工具调用和轨迹断言：

- `run`：`fn(str) -> str | {"output", "turns"}`——coding agent 用 `fn(task, env_dir)`
- `simulate`：`fn(messages: list[dict]) -> str`
- span 约定：工具 span 带 `tool.name`，LLM span 带 `gen_ai.usage.cost_usd`
  或标准的 token 数属性（`fisherman.tracing.set_token_usage` 帮你算），prompt 哈希放 `prompt.version`

## CI 门禁怎么工作

[示例工作流](.github/workflows/fisherman.yml) 在每个 PR 中，用目标分支的同一套
用例和 fixture 评测两个版本。`--record-only` 将断言失败保存为评测结果，执行错误
仍会使任务失败。`compare` 要求两边的用例 ID 和每个用例的采样数一致，结果不完整
或不匹配时返回 `1`，发现显著回归时返回 `2`。`--format markdown` 会把结论写进
任务摘要；基线通过的用例太少、门禁不可能拦截时，`--require-power` 会让任务失败。
离线示例使用 stub 裁判，无需密钥。

## 目录结构

```
src/fisherman/   tracing · storage · assertions · judge · retry · calibration
                  stats · compare · report · simulation · diff · distill · runner · cli
                  web + templates/ + static/   （只读看板，[web] extra）
examples/         toy + 真实（Kimi K3）agent、case、场景、金标集
tests/            离线 pytest 测试集，不联网、不需要 API key
```

## 变更日志

见 [CHANGELOG.md](CHANGELOG.md)。注意 0.2.0 修复了三处"门禁静默失效"的问题：
在 0.1.0 下会被拦截的临界对比，现在可能放行。0.4.0 又修复了更多同类问题：
一些以前能通过的评测集现在会失败，并说明原因。

## 许可证

[MIT](LICENSE)
