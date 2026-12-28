# oss-scout

> 当前版本：**v3.0**（`fb59972`）— 新增 `--repos` 核实模式、L0 宽词自举、入口纪律与 INTERNALS 单一出处。旧版标签见下方「版本」。

立项前开源调研 Skill：开始新项目、新功能或技术选型前，先按任务类型查有没有可复用的成熟开源成果，避免直接手搓。

`oss` = Open Source Software（开源软件），`scout` = 侦察。

## 一键安装

```sh
npx skills add wwzwy/oss-scout
```

会自动识别当前机器上支持的 agent，把 `skills/oss-scout/` 装到对应 skills 目录。

手工安装（任选其一）：

```sh
# Claude Code
git clone https://github.com/wwzwy/oss-scout.git
cp -R oss-scout/skills/oss-scout ~/.claude/skills/

# Codex
cp -R oss-scout/skills/oss-scout ~/.codex/skills/

# OpenCode
cp -R oss-scout/skills/oss-scout ~/.config/opencode/skills/
```

## 用法

加载 `oss-scout` 技能后，先判任务类型，再按渠道调研：

```sh
python3 skills/oss-scout/scripts/scout.py --type engineering --query "SVG animation easing"
```

- `--type`：任务类型，脚本实现 `engineering`；`paper` / `design` 见 `SKILL.md` 路由表手工查。
- 零依赖：只用 Python 标准库；可选环境变量 `GITHUB_TOKEN` 提高 GitHub API 额度。
- 单次调用拿满一页：GitHub `per_page=100`、npm `size=100`（v2，原 8），同配额候选数 12.5×。
- 响应里已有的信号本地重排：npm 按 score + log 月下载 + dependents，GitHub 按 star（archived 降权）；跨源/跨查询去重。
- 查询词自动规范化（去噪词、加 `in:name,description`）；`--raw-query` 可跳过。
- 宽词自举：原词结果偏薄时自动补一次「主词 in:name」（如 `workbuddy in:name`），找回被 AND 语义挡掉的项目。
- 缓存 24 小时（仅缓存成功结果，含 0 命中）；失败源只记 warning 不中断；npm license 取自搜索响应，缺失才补详情。
- 输出固定 JSON（含 `status`: `ok` / `partial` / `failed`；全源失败返回非零），另有 `by_source`（按源分区）、`name_matches`（名字含主词，不截断）与 `github_total_count`（响应已有字段，供后续闸门）。
- `--repos owner/name [owner/name ...]`：核实已知候选，直查 `/repos/{owner}/{name}`（core 池 60/h，与 search 10/min 独立），输出 `stars / pushed_at / license / archived` 与 `readme_url`；404 只给 name-search 候选提示（`hint_candidates`），不替代直查结果。
- 只收集候选，不做选型判断；**落盘 `PROJECT-RESEARCH.md` 也需用户点头**（一两轮咨询可只给结论行：项目 / 活跃 / license / 否决理由，不落盘）。实现细则见 `skills/oss-scout/INTERNALS.md`。

## 目录结构

```
oss-scout/
├── README.md
├── LICENSE
├── .gitignore
└── skills/oss-scout/
    ├── SKILL.md
    ├── INTERNALS.md
    ├── scripts/scout.py
    ├── templates/PROJECT-RESEARCH.md
    └── tests/test_scout.py      # python3 -m unittest discover -s tests
```

## 版本

| 版本 | Commit | 主要内容 |
| --- | --- | --- |
| **v3.0** | `fb59972` | `--repos` 核实模式（core 池、四字段、404 仅提示）、L0 宽词自举、`total_count`、入口纪律（落盘需点头/咨询跳过）、`INTERNALS.md` 单一出处 |
| v2 | `1621af5` | `per_page`/`size`=100、响应信号本地重排、license 缺失才补详情、查询规范化、跨源去重、`by_source`/`name_matches` |
| v1 | `532ea30` | GitHub + npm 候选收集、24h 缓存、限流降级 |

## 边界

这是「提示 + 工具」，不是强制门禁；触发靠 `SKILL.md` 的 `description` 与项目约定。GitHub API 限流按出口 IP 波动，不要把一次 403 当成「没有现成项目」。
