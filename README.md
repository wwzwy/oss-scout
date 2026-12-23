# oss-scout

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

- `--type`：任务类型，v1 脚本实现 `engineering`；`paper` / `design` 见 `SKILL.md` 路由表手工查。
- 零依赖：只用 Python 标准库；可选环境变量 `GITHUB_TOKEN` 提高 GitHub API 额度。
- 缓存 24 小时（仅缓存成功结果，含 0 命中）；失败源只记 warning 不中断。
- 输出固定 JSON（含 `status`: `ok` / `partial` / `failed`；全源失败返回非零）。
- 只收集候选，不做选型判断；按 `templates/PROJECT-RESEARCH.md` 落盘「用现成 / 二次开发 / 自建」及否决理由。

## 目录结构

```
oss-scout/
├── README.md
├── LICENSE
├── .gitignore
└── skills/oss-scout/
    ├── SKILL.md
    ├── scripts/scout.py
    └── templates/PROJECT-RESEARCH.md
```

## 边界

这是「提示 + 工具」，不是强制门禁；触发靠 `SKILL.md` 的 `description` 与项目约定。GitHub API 限流按出口 IP 波动，不要把一次 403 当成「没有现成项目」。
