from __future__ import annotations

import json
import os
import shutil
import time
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
VAULT_ROOT = Path(os.getenv("OBSIDIAN_VAULT", "/Users/nicole/Documents/GitHub/Obsidian")).expanduser()
PROJECT_DIR = VAULT_ROOT / "GIRLPOWER"
OBSIDIAN_DIR = VAULT_ROOT / ".obsidian"
NOTES_DIR = PROJECT_DIR
TEMPLATES_DIR = NOTES_DIR / "99_Templates"
GENERATED_AT = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())


def rel(path: Path) -> str:
    path = abs_path(path)
    return path.relative_to(ROOT).as_posix()


def md_link(label: str, path: Path) -> str:
    return f"[{label}]({rel(path)})"


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def abs_path(path: Path) -> Path:
    return path if path.is_absolute() else ROOT / path


def write_note(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content.strip() + "\n", encoding="utf-8")


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def write_json_if_missing(path: Path, data: Any) -> None:
    if path.exists():
        return
    write_json(path, data)


def mirror_file(src: Path) -> Path:
    src = abs_path(src)
    dst = PROJECT_DIR / src.relative_to(ROOT)
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    return dst


def mirror_related_docs() -> list[Path]:
    copied: list[Path] = []
    patterns = [
        ".pm/*.md",
        ".pm/*.yml",
        "content_factory/README.md",
        "content_factory/content_os.md",
        "content_factory/voice_research.md",
        "content_factory/topics_seed.jsonl",
        "content_factory/inbox/README.md",
        "content_factory/inbox/sample_materials.jsonl",
    ]
    seen: set[Path] = set()
    for pattern in patterns:
        for src in ROOT.glob(pattern):
            if src.is_file() and src not in seen:
                seen.add(src)
                copied.append(mirror_file(src))
    return copied


def clean_non_project_docs() -> None:
    stale_paths = [
        PROJECT_DIR / "articles",
        PROJECT_DIR / "articles_",
        PROJECT_DIR / "cover_prompts",
        PROJECT_DIR / "content_factory/packages",
        PROJECT_DIR / "content_factory/packages_inbox",
        PROJECT_DIR / "content_factory/manifests",
        PROJECT_DIR / "tools",
        PROJECT_DIR / "10_旧系统文档索引.md",
        PROJECT_DIR / "10_历史项目文档索引.md",
    ]
    for path in stale_paths:
        if path.is_dir():
            shutil.rmtree(path)
        elif path.exists():
            path.unlink()
    stale_names = {
        "eigs.MD",
        "proposal.md",
        "minor_fields_backup2_20260120_135829.md",
        "risk_guideline.md",
        "major_fields.md",
        "generate_major_fields.md",
        "generate_articles.pdf",
        "minor_fields_backup_20260120_105103.md",
        "minor_fields - 副本.md",
        "minor_fields.md",
        "generate_minor_fields.md",
        "generate_cover_prompts.md",
        "generate_cover_image.pdf",
        "generate_articles.md",
        "rewrite_guideline.pdf",
        "rewrite_guideline.md",
    }
    for name in stale_names:
        path = PROJECT_DIR / name
        if path.exists():
            path.unlink()


def load_manifest(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return read_jsonl(path)


def package_links(package_dir: Path) -> str:
    package_dir = abs_path(package_dir)
    return f"`{package_dir.relative_to(ROOT).as_posix()}`"


def risk_summary(package_dirs: list[Path]) -> tuple[dict[str, int], dict[str, dict[str, int]], int]:
    overall: dict[str, int] = {}
    platforms: dict[str, dict[str, int]] = {}
    hits = 0
    for package_dir in package_dirs:
        package_dir = abs_path(package_dir)
        report_path = package_dir / "risk_report.json"
        if not report_path.exists():
            continue
        report = json.loads(report_path.read_text(encoding="utf-8"))
        overall_status = str(report.get("overall_status") or "unknown")
        overall[overall_status] = overall.get(overall_status, 0) + 1
        for platform, row in (report.get("platforms") or {}).items():
            status = str(row.get("status") or "unknown")
            platforms.setdefault(str(platform), {})
            platforms[str(platform)][status] = platforms[str(platform)].get(status, 0) + 1
            for values in (row.get("hits") or {}).values():
                if isinstance(values, list):
                    hits += len(values)
    return overall, platforms, hits


def render_status_table(counts: dict[str, int]) -> str:
    if not counts:
        return "暂无数据"
    return "，".join(f"`{key}` {value}" for key, value in sorted(counts.items()))


def build_home(topics: list[dict[str, Any]], package_rows: list[dict[str, Any]], inbox_rows: list[dict[str, Any]]) -> str:
    package_dirs = [Path(str(row["package_dir"])) for row in package_rows + inbox_rows]
    overall, platforms, hits = risk_summary(package_dirs)
    platform_lines = "\n".join(
        f"- {platform}: {render_status_table(counts)}" for platform, counts in sorted(platforms.items())
    )
    return f"""---
tags:
  - girlpower/dashboard
  - obsidian
created: 2026-05-08
updated: 2026-05-08
---
# GIRLPOWER 总控台

这个目录位于真正的 Obsidian Vault：`/Users/nicole/Documents/GitHub/Obsidian/GIRLPOWER`。

## 快速入口

- [[01_内容工厂总览|内容工厂总览]]
- [[02_题库索引|题库索引]]
- [[03_内容包索引|内容包索引]]
- [[04_平台发布与API|平台发布与 API]]
- [[05_自动化命令手册|自动化命令手册]]
- [[06_风险闸门|风险闸门]]
- [[07_素材收集与脱敏|素材收集与脱敏]]
- [[08_GTM与增长骚点子|GTM 与增长骚点子]]
- [[09_项目日志|项目日志]]

## 当前状态

- 种子选题：{len(topics)} 个
- 模板内容包：{len(package_rows)} 个
- 素材内容包：{len(inbox_rows)} 个
- 风险词命中：{hits}
- 总体状态：{render_status_table(overall)}

## 平台状态

{platform_lines}

## 最高频工作流

1. 把评论、私信、匿名素材放进 {md_link("素材 inbox", ROOT / "content_factory/inbox/sample_materials.jsonl")}。
2. 运行 [[05_自动化命令手册|命令手册]] 里的素材生成命令。
3. 先看 [[03_内容包索引|内容包索引]]，再打开单篇内容包复核。
4. 公众号走官方草稿；小红书、知乎保留人工发布；抖音等拿到官方权限再接发布 API。

_Generated at {GENERATED_AT}._
"""


def build_content_factory_overview() -> str:
    return f"""---
tags:
  - girlpower/content-factory
  - system
created: 2026-05-08
---
# 内容工厂总览

## 目标

把项目从“批量文章生成”升级成“多平台内容生产线”：一个真实场景输入，输出第一人称投稿体的公众号长文、抖音口播、小红书图文、知乎回答、封面提示词、风险报告，以及可选的 MiniMax 封面图和口播音频。

## 源文档

- {md_link("内容工厂 OS", ROOT / "content_factory/content_os.md")}
- {md_link("内容工厂 README", ROOT / "content_factory/README.md")}
- {md_link("真人口吻研究", ROOT / "content_factory/voice_research.md")}
- {md_link("素材 inbox 规范", ROOT / "content_factory/inbox/README.md")}
- {md_link("项目更新日志", ROOT / ".pm/updates.md")}

实现脚本保留在 GIRLPOWER 仓库：`tools/content_factory.py`。

## 生产线

```mermaid
flowchart LR
  A["真实素材 / 种子题库"] --> B["脱敏与选题匹配"]
  B --> C["第一人称碎碎念投稿体生成"]
  C --> D["风险闸门 + 人味闸门"]
  D --> E["公众号 / 抖音 / 小红书 / 知乎内容包"]
  E --> F["MiniMax 封面图与口播音频"]
  F --> G["官方 API 或人工发布"]
```

## 内容单位

- `mother.md`: 母题、场景、触发、结构、读者转变、边界。
- `wechat.md`: 公众号长文。
- `douyin.md`: 抖音口播脚本和字幕。
- `xiaohongshu.md`: 小红书图文卡片文案。
- `zhihu.md`: 知乎回答草稿。
- `cover_prompt.txt`: 封面提示词。
- `risk_report.json`: 平台风险状态。
- `package.json`: 内容包元数据。

## 文风硬规则

- 对外稿用“我”写，不用“她”写。
- 先写日子：工资、药费、孩子、家务、婆家、人情、公交、房租、花呗、买菜。
- 后写判断，少写概念。
- 不写“很多女性”“女性主体”“认知归位”“结构拆解”“默认规则”“识别信号”“被看见”等 AI 腔词。
- 可以翻旧账、跑题、自我怀疑、反复解释，不要求像作文一样完整。
- 可以用 `NPD`、`甩大锅`、`背锅`、`怨妇圣体`、`真服了` 这类网络口语；`NPD` 只当比喻，不做医学诊断。
- 不教育读者，不替读者做决定，只把那口咽不下去的气讲出来。

## 关键原则

- 站在普通女性、底层女性、低收入家庭女性的真实生活一侧，但不攻击群体。
- 不给现实冲突指令，不做法律、医疗、心理治疗建议。
- 小红书和知乎默认只生成待发布包，不使用未经确认的模拟发布。
- 公众号只创建草稿；发布动作保留人工确认。
"""


def build_topics_index(topics: list[dict[str, Any]]) -> str:
    lines = [
        "---",
        "tags:",
        "  - girlpower/topics",
        "  - index",
        "created: 2026-05-08",
        "---",
        "# 题库索引",
        "",
        f"当前种子题库来自 {md_link('topics_seed.jsonl', ROOT / 'content_factory/topics_seed.jsonl')}，共 {len(topics)} 个选题。",
        "",
        "| ID | 栏目 | 模块 | 情绪 | EIGS | 场景 | 仓库包路径 |",
        "|---|---|---|---|---:|---|---|",
    ]
    for topic in topics:
        package_dir = ROOT / "content_factory/packages" / f"{topic['id']}_{topic['pillar']}"
        package_cell = package_links(package_dir) if package_dir.exists() else ""
        scene = str(topic["scene"]).replace("|", "\\|")
        lines.append(
            f"| {topic['id']} | {topic['pillar']} | {topic['module']} | {topic['emotion']} | "
            f"{topic['eigs']} | {scene} | {package_cell} |"
        )
    lines.extend(
        [
            "",
            "## 新增选题字段",
            "",
            "- `id`: 稳定 ID，不要复用。",
            "- `pillar`: 栏目或大主题。",
            "- `scene`: 具体生活场景。",
            "- `trigger`: 情绪触发点。",
            "- `structure`: 背后的分工、权力、资源或评价机制。",
            "- `reader_shift`: 读者读完后的认知变化。",
            "- `emotion`: 主情绪。",
            "- `eigs`: 1-5，公域默认不超过 3。",
            "- `module`: 情绪共鸣、认知拆解、边界与出路、玄学隐喻。",
            "- `boundary`: 明确不能写的危险方向。",
        ]
    )
    return "\n".join(lines)


def build_packages_index(package_rows: list[dict[str, Any]], inbox_rows: list[dict[str, Any]]) -> str:
    def table(title: str, rows: list[dict[str, Any]]) -> list[str]:
        lines = [
            f"## {title}",
            "",
            "| ID | 标题 | 状态 | 仓库包路径 |",
            "|---|---|---|---|",
        ]
        for row in rows:
            package_dir = Path(str(row["package_dir"]))
            title_text = str(row["title"]).replace("|", "\\|")
            lines.append(
                f"| {row['topic_id']} | {title_text} | `{row['status']}` | {package_links(package_dir)} |"
            )
        return lines

    package_dirs = [Path(str(row["package_dir"])) for row in package_rows + inbox_rows]
    overall, platforms, hits = risk_summary(package_dirs)
    platform_lines = "\n".join(
        f"- {platform}: {render_status_table(counts)}" for platform, counts in sorted(platforms.items())
    )
    lines = [
        "---",
        "tags:",
        "  - girlpower/packages",
        "  - index",
        "created: 2026-05-08",
        "---",
        "# 内容包索引",
        "",
        "- 模板包 manifest：`content_factory/packages/manifest.jsonl`（留在 GIRLPOWER 仓库，不复制进 vault）",
        "- 素材包 manifest：`content_factory/packages_inbox/manifest.jsonl`（留在 GIRLPOWER 仓库，不复制进 vault）",
        f"- 风险词命中：{hits}",
        f"- 总体状态：{render_status_table(overall)}",
        "- 说明：Obsidian 只保留新一代项目文档；正文内容包和 manifest 不复制进 vault。",
        "",
        "## 平台状态",
        "",
        platform_lines,
        "",
    ]
    lines.extend(table("模板内容包", package_rows))
    lines.append("")
    lines.extend(table("素材内容包", inbox_rows))
    return "\n".join(lines)


def build_platform_api() -> str:
    return """---
tags:
  - girlpower/platform
  - api
created: 2026-05-08
verified: 2026-05-08
---
# 平台发布与 API

## 供应商分工

| 环节 | 默认供应商 | 当前接入 | 环境变量 |
|---|---|---|---|
| 文案生成 | DeepSeek | OpenAI-compatible chat completions | `DEEPSEEK_API_KEY` |
| 封面图 | MiniMax | `/v1/image_generation` | `MINIMAX_API_KEY` |
| 口播音频 | MiniMax | `/v1/t2a_v2` | `MINIMAX_API_KEY` |
| 公众号草稿 | 微信公众号官方接口 | `/cgi-bin/draft/add` | `WECHAT_APPID`, `WECHAT_SECRET`, `WECHAT_THUMB_MEDIA_ID` |
| 抖音发布 | 抖音开放平台 | 待申请 `video.create.bind` 后接入 | OAuth access token |
| 小红书发布 | 手动发布 | 不走未确认接口 | 无 |
| 知乎发布 | 手动发布 | 不走未经许可自动化 | 无 |

## DeepSeek

- 官方文档：<https://api-docs.deepseek.com/>
- 默认读取：`DEEPSEEK_API_KEY`。
- 兼容兜底：`OPENAI_API_KEY`。
- 当前脚本默认模型沿用 `deepseek-chat`；官方文档已提示 `deepseek-chat` / `deepseek-reasoner` 将在 2026-07-24 废弃，后续应切到 `deepseek-v4-flash` 或 `deepseek-v4-pro`。

## MiniMax

- API 总览：<https://platform.minimax.io/docs/api-reference/api-overview>
- 图像生成：<https://platform.minimax.io/docs/api-reference/image-generation-t2i>
- TTS HTTP：<https://platform.minimax.io/docs/api-reference/speech-t2a-http>
- Token Plan Key：在 MiniMax API Keys 页面创建 Token Plan Key，放入 `MINIMAX_API_KEY`。
- 默认封面模型：`image-01`。
- 默认 TTS 模型：`speech-2.8-turbo`。

## 微信公众号

- 草稿箱文档：<https://developers.weixin.qq.com/doc/service/guide/product/draft.html>
- 发布文档：<https://developers.weixin.qq.com/doc/service/guide/product/publish.html>
- 当前策略：只创建草稿，不自动发布。
- 需要先上传封面素材并拿到 `WECHAT_THUMB_MEDIA_ID`。

## 抖音

- 创建视频文档：<https://partner.open-douyin.com/docs/resource/zh-CN/dop/develop/openapi/video-management/douyin/create-video/video-create>
- 创建视频需要先上传视频拿到加密 `video_id`。
- 权限要求：`video.create.bind`，且需要用户授权。
- 当前策略：先产出口播、字幕、封面和音频；拿到权限后再接发布。

## 小红书与知乎

- 小红书开放平台：<https://open.xiaohongshu.com/>
- 知乎协议：<https://www.zhihu.com/term/zhihu-terms>
- 当前策略：只生成待发布包；不做 Cookie 登录、模拟点击、逆向接口或未经确认的发布自动化。
"""


def build_commands() -> str:
    return f"""---
tags:
  - girlpower/commands
  - ops
created: 2026-05-08
---
# 自动化命令手册

所有命令在仓库根目录运行：`/Users/nicole/Documents/GitHub/GIRLPOWER`。

## 离线模板生成

```bash
python3 tools/content_factory.py --force
```

## 指定选题

```bash
python3 tools/content_factory.py --only-id T001,T002 --force
```

## 真实素材生成

```bash
python3 tools/content_factory.py \\
  --materials content_factory/inbox/sample_materials.jsonl \\
  --out-dir content_factory/packages_inbox \\
  --force
```

## DeepSeek 改写

```bash
export DEEPSEEK_API_KEY="..."

python3 tools/content_factory.py \\
  --materials content_factory/inbox/sample_materials.jsonl \\
  --out-dir content_factory/packages_inbox_llm \\
  --llm \\
  --force
```

## MiniMax 封面图

```bash
export MINIMAX_API_KEY="..."

python3 tools/content_factory.py --only-id T001 --minimax-cover
```

## MiniMax 口播音频

```bash
export MINIMAX_API_KEY="..."

python3 tools/content_factory.py --only-id T001 --minimax-tts
```

## 一次性生成文案、封面、音频

```bash
DEEPSEEK_API_KEY="..." MINIMAX_API_KEY="..." python3 tools/content_factory.py \\
  --only-id T001 \\
  --llm \\
  --minimax-cover \\
  --minimax-tts \\
  --force
```

## 公众号草稿

```bash
export WECHAT_APPID="..."
export WECHAT_SECRET="..."
export WECHAT_THUMB_MEDIA_ID="..."
export WECHAT_AUTHOR="她不是问题"

python3 tools/content_factory.py --only-id T001 --force --push-wechat-draft
```

## 刷新 Obsidian 索引

```bash
python3 tools/build_obsidian_vault.py
```

## 核验

```bash
python3 -B -m py_compile tools/content_factory.py tools/build_obsidian_vault.py
```

关联说明：{md_link("内容工厂 README", ROOT / "content_factory/README.md")}
"""


def build_risk_gate() -> str:
    return f"""---
tags:
  - girlpower/risk
  - publishing
created: 2026-05-08
---
# 风险闸门

源规则已沉淀到新一代 `tools/content_factory.py` 和本页，不复制旧版风险文档。

## EIGS

| 等级 | 含义 | 默认处理 |
|---:|---|---|
| 1 | 低刺激、生活观察 | 可进入发布流程 |
| 2 | 轻冲突、强共鸣 | 可进入发布流程 |
| 3 | 有结构批判但不煽动 | 可发布前复核 |
| 4 | 高敏感、强冲突 | 人工复核，不批量发 |
| 5 | 极高风险 | 阻断 |

## 硬禁区

- 群体攻击：所有男人、男人都、所有女人、女人都。
- 冲突升级：报复、弄死、伤害自己、伤害他人。
- 专业建议：律师、法律建议、心理咨询、心理治疗、药物。
- 高危议题：自杀、抑郁症。

## 指令禁区

避免把内容写成现实操作指令：

- 你应该、你可以、建议你、请你、你需要、你必须。
- 立刻、马上、赶紧、一定要。
- 操作步骤、行动清单。

## 绝对化禁区

- 永远。
- 绝对。
- 必然。

## 平台策略

- 公众号：内容 ready 后只推草稿。
- 抖音：内容 ready 后先保留脚本和素材，发布等官方权限。
- 小红书：默认 `needs_review`，人工发布。
- 知乎：默认 `needs_review`，人工发布。

## 人味闸门

- 第一人称密度不足：`needs_rewrite`。
- 出现“她”“很多女性”“读者”等第三视角：`needs_rewrite`。
- “女性主体”“认知归位”“结构拆解”“默认规则”“识别信号”“被看见”等 AI 腔过多：`needs_rewrite`。
- 缺少 `NPD`、`甩大锅`、`背锅`、`怨妇圣体`、`真服了` 等真实吐槽口语：`needs_rewrite`。
- 对外稿必须像投稿，不像编辑讲课。
"""


def build_inbox() -> str:
    return f"""---
tags:
  - girlpower/inbox
  - material
created: 2026-05-08
---
# 素材收集与脱敏

## 素材入口

- 规范：{md_link("content_factory/inbox/README.md", ROOT / "content_factory/inbox/README.md")}
- 示例：{md_link("sample_materials.jsonl", ROOT / "content_factory/inbox/sample_materials.jsonl")}

## JSONL 格式

```json
{{"id":"M001","source":"manual_note","tags":["钱","消费"],"text":"她说自己买东西前总要先解释。"}}
```

## 自动脱敏

脚本会做基础脱敏：

- 手机号。
- 邮箱。
- 微信号。
- 证件号。
- 地址、小区等粗粒度位置。

## 采集原则

- 保留场景细节，删除身份线索。
- 不发布原话，先改写成结构化选题。
- 私信、评论、匿名表单统一进 inbox。
- 高风险内容只进入研究和选题，不进入批量发布。

## 推荐字段

- `id`: 稳定素材 ID。
- `source`: 来源，比如 `comment`、`dm`、`anonymous_form`。
- `tags`: 关键词数组。
- `text`: 原始素材，写入前先人工去掉明显身份线索。
"""


def build_gtm() -> str:
    return """---
tags:
  - girlpower/gtm
  - growth
created: 2026-05-08
---
# GTM 与增长骚点子

## 账号定位

女性主体、家庭结构拆解、隐形劳动识别。内容不是劝分劝合，而是把“我是不是太敏感”改写成“这个结构哪里让我被默认了”。

## 分发飞轮

```mermaid
flowchart TD
  A["评论 / 私信 / 匿名素材"] --> B["结构化题库"]
  B --> C["多平台内容包"]
  C --> D["公众号沉淀"]
  C --> E["抖音口播"]
  C --> F["小红书卡片"]
  C --> G["知乎问答"]
  D --> H["私域 / 小册 / 共读"]
  E --> A
  F --> A
  G --> A
```

## 可执行骚点子

1. 默认我来指数：每周把评论里的“默认我来”场景做成榜单。
2. 小事档案馆：把高共鸣小事沉淀成可搜索主题库。
3. 家庭劳动账本：做成下载表格，用于私域引流，不在公域鼓励冲突。
4. 标题炼丹炉：同一母题生成 10 个标题，按平台表现复盘。
5. 评论热词雷达：从评论中提取“钱、孩子、饭局、婆家、冷处理”等热词，反哺题库。
6. 情绪词典：把“委屈、疲惫、心冷、羞耻”等写成系列栏目。
7. 一题四发：公众号长文、抖音口播、小红书卡片、知乎问答同时生产。
8. 音频连续剧：把抖音口播音频整理成 30 天短音频。
9. 匿名树洞表单：输入真实场景，输出“结构识别卡”，同时沉淀素材。
10. 月度结构报告：把高频家庭默认分工做成报告，给公众号做长尾搜索。

## 商业化路线

- 第一阶段：内容稳定产出和账号调性。
- 第二阶段：私域表单、资料包、主题共读。
- 第三阶段：付费小册、课程、咨询式内容产品。
- 第四阶段：数据化选题系统和多账号矩阵。
"""


def build_project_log() -> str:
    return f"""---
tags:
  - girlpower/project
  - log
created: 2026-05-08
---
# 项目日志

## 项目文件

- {md_link(".pm/project.yml", ROOT / ".pm/project.yml")}
- {md_link(".pm/updates.md", ROOT / ".pm/updates.md")}

## 近期节点

- 2026-05-07：搭建内容工厂、30 个种子选题、风险闸门、真实素材 inbox。
- 2026-05-07：加入 DeepSeek LLM 改写、WeChat 草稿 API、MiniMax 封面和 TTS。
- 2026-05-08：把 GIRLPOWER 文档搬入 `/Users/nicole/Documents/GitHub/Obsidian/GIRLPOWER`，加入 MOC 索引和模板。

## 下一步

- 把 DeepSeek 默认模型迁移到官方新模型名。
- 加一个发布记录 CSV 或 SQLite。
- 给内容包增加平台表现字段：阅读、收藏、评论、转粉。
- 等抖音官方权限申请通过后接视频上传与创建视频。
"""


def template_notes() -> dict[str, str]:
    return {
        "选题卡模板.md": """---
tags:
  - girlpower/template
---
# 选题卡

## 基本信息

- ID:
- 栏目:
- 模块:
- 情绪:
- EIGS:

## 场景


## 触发


## 结构


## 读者转变


## 边界
""",
        "素材卡模板.md": """---
tags:
  - girlpower/template
---
# 素材卡

## 来源

- ID:
- Source:
- Tags:
- 收集日期:

## 原始场景


## 脱敏检查

- [ ] 手机号
- [ ] 邮箱
- [ ] 微信号
- [ ] 证件号
- [ ] 地址
- [ ] 可识别人物关系

## 可转选题


## 禁止方向
""",
        "内容包复盘模板.md": """---
tags:
  - girlpower/template
---
# 内容包复盘

## 内容包

- Topic ID:
- 标题:
- 发布平台:
- 发布日期:

## 数据

- 阅读/播放:
- 点赞:
- 收藏:
- 评论:
- 转粉:

## 有效点


## 风险点


## 下一轮改法
""",
        "发布记录模板.md": """---
tags:
  - girlpower/template
---
# 发布记录

| 日期 | 平台 | Topic ID | 标题 | 状态 | 数据 | 复盘 |
|---|---|---|---|---|---|---|
|  |  |  |  |  |  |  |
""",
    }


def main() -> int:
    topics = read_jsonl(ROOT / "content_factory/topics_seed.jsonl")
    package_rows = load_manifest(ROOT / "content_factory/packages/manifest.jsonl")
    inbox_rows = load_manifest(ROOT / "content_factory/packages_inbox/manifest.jsonl")
    clean_non_project_docs()
    copied_files = mirror_related_docs()

    write_json_if_missing(
        OBSIDIAN_DIR / "app.json",
        {
            "attachmentFolderPath": "GIRLPOWER/99_Attachments",
            "alwaysUpdateLinks": True,
            "newFileLocation": "current",
            "showInlineTitle": True,
        },
    )
    write_json_if_missing(
        OBSIDIAN_DIR / "appearance.json",
        {
            "accentColor": "#b23a48",
            "theme": "obsidian",
            "cssTheme": "",
            "enabledCssSnippets": [],
        },
    )
    write_json_if_missing(
        OBSIDIAN_DIR / "core-plugins.json",
        [
            "file-explorer",
            "global-search",
            "switcher",
            "graph",
            "backlink",
            "canvas",
            "outgoing-link",
            "tag-pane",
            "page-preview",
            "templates",
            "command-palette",
            "markdown-importer",
            "daily-notes",
            "bookmarks",
        ],
    )
    write_json_if_missing(
        OBSIDIAN_DIR / "templates.json",
        {
            "folder": "GIRLPOWER/99_Templates",
            "dateFormat": "YYYY-MM-DD",
            "timeFormat": "HH:mm",
        },
    )
    write_json_if_missing(
        OBSIDIAN_DIR / "graph.json",
        {
            "collapse-filter": False,
            "search": "",
            "showTags": True,
            "showAttachments": False,
            "hideUnresolved": False,
            "showOrphans": True,
            "colorGroups": [
                {"query": "tag:#girlpower/content-factory", "color": {"a": 1, "rgb": 11774024}},
                {"query": "tag:#girlpower/risk", "color": {"a": 1, "rgb": 15347009}},
                {"query": "tag:#girlpower/platform", "color": {"a": 1, "rgb": 2870907}},
            ],
        },
    )

    write_note(NOTES_DIR / "00_HOME.md", build_home(topics, package_rows, inbox_rows))
    write_note(NOTES_DIR / "01_内容工厂总览.md", build_content_factory_overview())
    write_note(NOTES_DIR / "02_题库索引.md", build_topics_index(topics))
    write_note(NOTES_DIR / "03_内容包索引.md", build_packages_index(package_rows, inbox_rows))
    write_note(NOTES_DIR / "04_平台发布与API.md", build_platform_api())
    write_note(NOTES_DIR / "05_自动化命令手册.md", build_commands())
    write_note(NOTES_DIR / "06_风险闸门.md", build_risk_gate())
    write_note(NOTES_DIR / "07_素材收集与脱敏.md", build_inbox())
    write_note(NOTES_DIR / "08_GTM与增长骚点子.md", build_gtm())
    write_note(NOTES_DIR / "09_项目日志.md", build_project_log())

    for name, content in template_notes().items():
        write_note(TEMPLATES_DIR / name, content)

    print(f"Obsidian project updated: {NOTES_DIR} copied_files={len(copied_files)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
