---
name: oss-scout
description: 开始新项目、新功能或技术选型前，先按任务类型查有没有可复用的成熟开源成果，避免直接手搓。用于在立项、选框架、选库、找现成实现、评估「用现成 / 二次开发 / 自建」时触发；用户说「有没有现成的」「先调研一下」「别重复造轮子」「先查开源」或任何新项目开工前的准备阶段都应加载本技能。支持工程/框架、论文/算法、设计/素材三类路由。
---

# oss-scout：立项前开源调研

**核心原则：先判任务类型，再路由到对应渠道，用对应标准评估。** 不做万能搜索，也不承诺强制拦截——这是「提示 + 工具」，触发靠本文件的 `description` 与项目约定。

## 0. 跳过门槛（先判断要不要调研）

以下情况直接跳过，不跑脚本、不写结论文件：

- 两行小改动、纯本地脚本、明确只改一个文件的 trivial 任务；
- 用户已明确选定方案，只要执行、不要选型；
- 纯问答、闲聊或调试已有代码。

其余情况进入下面流程。

**开工前先读已有结论**：检查 `<project>/PROJECT-RESEARCH.md` 是否存在；有则先读取并复用，不再重复检索。只有结论缺失、需求明显变化或用户要求重查时才继续。

## 1. 任务类型路由

先判主类型（可选副类型），再按渠道与评估信号查：

| 类型 | 主渠道 | 备选 | 评估信号 | 交付倾向 |
| --- | --- | --- | --- | --- |
| 工程 / 框架（v1 脚本已实现） | GitHub Search API、npm registry search | github.com 网页搜索、awesome 清单 | 最近提交、维护活跃度、SPDX license、API 稳定性、依赖量（star 只是弱信号） | 直接用 / 二次开发 / 自建 |
| 论文 / 算法（v1 仅文档） | arXiv API、Semantic Scholar、OpenAlex | 会议官网、Papers with Code | 引用数、发表 venue、是否有官方代码、可复现性 | 读哪几篇 + 用谁的实现 |
| 设计 / 素材（v1 仅文档） | 组件库、模板站、npm 主题包 | awesome 清单 | 授权、可定制性、平台适配 | 直接套用 / 改 |

支持「主类型 + 可选副类型」：例如动画项目 = 工程主 + 论文副。副类型按对应渠道补查，不混进同一张候选表打分。

## 2. 跑脚本收候选

```sh
python3 scripts/scout.py --type engineering --query "SVG animation easing"
```

- `--type` 可重复，第一个为主类型；v1 脚本只实现 `engineering`，传入副类型时会在 `warnings` 里明确提示未实现，`paper` / `design` 请按上表手工查对应渠道。
- 查询词用**项目名或核心术语**（如 `pelican-bicycle`、`bicycle IK`），不要用整句需求；GitHub 按名字/描述匹配，整句会漏掉 high-star 的现成项目，npm 搜索还会退化成无关词。脚本 v2 会对整句自动规范化（去噪词、超过 10 个词才截断、加 `in:name,description`），仍建议源头就写术语。
- 零依赖：只用 Python 标准库；token 从环境变量 `GITHUB_TOKEN` 读取（可选，匿名额度按出口 IP 波动）。
- 单次调用拿满一页：GitHub `per_page=100`、npm `size=100`（v1 是 8），同一配额下候选数 12.5×；npm 结果按 `score + 2·log10(1+月下载) + 0.5·log10(1+dependents)` 重排（`score < 80` 的弱匹配不享流行度加成，沉到后面），GitHub 按 star 且 archived 降权；跨源/跨查询自动去重。
- 宽词自举（L0）：原词（AND 语义）结果偏薄时——总数 < 20，或前 5 名里名字含主词的最高 star < 100——自动再用**主词**做一次 `in:name` 检索（如 `workbuddy in:name`），同配额多 1 次调用。实测 `workbuddy account pool` 漏掉的 `ithtelab/workbuddy-manager`(3845★) 由此找回。输出里 `broad_query` 记录是否触发。
- 输出 `by_source`（github / npm 各自分区排序，npm 的 Top 不再被 GitHub 压下去）和 `name_matches`（名字含主词的全部候选，不截断）。
- 本地缓存默认 24 小时：请求成功（含 0 命中）才写缓存，请求失败/限流只记 warning、不写缓存，避免把限流冻住或反复撞 API。npm 的 license 取自搜索响应，仅缺失时才补详情；详情调用失败不写缓存，不会把 `unknown` 冻 24 小时。
- 输出固定 JSON（含 `status`: `ok` / `partial` / `failed`；全源失败时返回非零退出码），**只收候选，不做选型判断**；Markdown 表格与结论由 agent 基于模板撰写。
- npm 的 `stars` 恒为 `null`（搜索接口无此字段）；`license` 主要取自搜索响应本身（实测仅 ~3% 缺失），缺失时才补包详情，取不到记 `unknown`。输出里带 `downloads_monthly` / `dependents` / `score` / `repository`（repository 可与 GitHub 候选交叉去重）。拿到具体 Python 包名后用 `https://pypi.org/pypi/<pkg>/json` 补详情；该接口不是关键词搜索入口。

## 3. 决策与落盘

1. 从候选中取 Top 3–5，按该类型的评估信号对比，明确给出「用现成 / 二次开发 / 自建」之一，并写明**否决理由**。
2. 按 `templates/PROJECT-RESEARCH.md` 落盘到 `<project>/PROJECT-RESEARCH.md`，随项目走。
3. 共享是角色约定：谁跑谁写，交接或多人协作时显式把这份文件指给下一个人/下一个 agent，不假设系统会自动共享。

## 4. 本机联网注意（避免空转）

- 通用搜索引擎（Google / DuckDuckGo / Brave）常超时或重置，Bing 多被导到中国区节点；不要在这些上反复换词打转。
- 优先直连一手源：`api.github.com`、`registry.npmjs.org`、`pypi.org`、`read_page` 抓官方文档；被挡时换工具或换一手源，不把一次 403 断言为「站点一定被挡」。
- API 限流按出口 IP 波动（同一源可能一次 200、一次 403），靠缓存与降级处理，不假设稳定。
- 交叉印证再下结论；区分「已证实」与「未证实」，碰壁即如实报告并中断，不循环检索。
