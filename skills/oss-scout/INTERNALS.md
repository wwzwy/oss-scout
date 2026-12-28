# oss-scout 实现细则（INTERNALS）

本文件是脚本实现细节的**单一出处**：SKILL.md 只保留「什么时候用、怎么调、怎么下结论」，数值公式、阈值、缓存语义与字段契约以本文件和 `scripts/scout.py --help` 为准。改动脚本时同步更新本文件，避免两处漂移。

## 1. 两种形状与调用

```sh
# 发现：关键词找候选
python3 scripts/scout.py --type engineering --query "SVG animation easing"

# 核实：已知 owner/name 直查元数据
python3 scripts/scout.py --type engineering --repos zotero/zotero logseq/logseq
```

- `--type` 可重复，第一个为主类型；脚本只实现 `engineering`，副类型 `paper` / `design` 会在 `warnings` 里提示未实现，按 SKILL.md 路由表手工查。
- `--per-page`（默认 100，GitHub 上限 100）、`--npm-size`（默认 100，npm 上限 250）、`--raw-query`（跳过查询规范化，不推荐）。

## 2. 查询规范化与 L0 宽词自举

- `normalize_query`：去噪词与单字符词、超过 10 个词才截断、GitHub 默认加 `in:name,description`；`in:readme` / `topic:` 会被 `strip_banned_qualifiers` 剥离（实测会把无关 5 万 star 大仓顶上来）。
- L0 宽词自举：原词（AND 语义）结果偏薄时——总数 < 20，或前 5 名里名字含主词的最高 star < 100——自动用**主词**做一次 `in:name` 检索（如 `workbuddy in:name`），同配额多 1 次调用，失败只 warning 不降级 `status`。实测 `workbuddy account pool` 漏掉的 `ithtelab/workbuddy-manager`(3845★) 由此找回。是否触发记在 `broad_query`。

## 3. 排序与字段

- 单次调用拿满一页：GitHub `per_page=100`、npm `size=100`（v1 是 8），同一配额下候选数 12.5×。
- npm 本地重排：`score + 2·log10(1+downloads_monthly) + 0.5·log10(1+dependents)`；`score < 80` 的弱匹配不享流行度加成，避免高下载弱相关包挤进头部。输出带 `downloads_monthly` / `dependents` / `score` / `repository`。
- GitHub 按 star 排序，`archived` 降权；`github_search` 同时保留响应里的 `total_count` 供后续 thin 分支与稀有词闸门使用。
- `license`：npm 取自搜索响应 `package.license`，仅缺失时补包详情（实测缺失 ~3%），取不到记 `unknown`；GitHub 取 `license.spdx_id`。详情调用失败不写缓存。
- `--repos` 核实模式走 `/repos/{owner}/{name}`（GitHub **core 池 60/h**，与 search 10/min 独立，search 403 时仍可用），输出必须含核实四字段 `stars / pushed_at / license / archived`，顺手带 `readme_url`。404 时仅以 `warnings` 给出仓库名 search 候选提示，**绝不自动替代直查结果**（常见词会捞回无关仓）。与 `user:<owner>` 列仓库同属精确核实路径。
- 输出固定 JSON：`status`（`ok` / `partial` / `failed`，全源失败返回非零退出码）、`candidates`、`by_source`（github / npm 各自分区排序，避免 npm 头部被 GitHub 压下去）、`name_matches`（名字含主词的全部候选，不截断）、`warnings`。只收候选，不做选型判断。
- 拿到具体 Python 包名后用 `https://pypi.org/pypi/<pkg>/json` 补详情；该接口不是关键词搜索入口。

## 4. 缓存与限流

- 缓存默认 24 小时，按 `kind:query` 分文件；请求成功（含 0 命中）才写缓存，请求失败/限流只记 warning、不写缓存，避免把限流冻住或反复撞 API。
- `--repos` 使用独立缓存命名空间（`repos:` 前缀），不与搜索缓存混用；`http.client.HTTPException`（如 `IncompleteRead`）归一为 `OSError`，一律降级为 `partial` 而非崩溃。
- 零依赖：只用 Python 标准库；token 从环境变量 `GITHUB_TOKEN` 读取（可选，匿名额度按出口 IP 波动）。
