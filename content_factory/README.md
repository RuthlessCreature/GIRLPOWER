# Content Factory

内容工厂第一版：从 30 个高价值种子选题生成多平台内容包。

## 生成全部内容包

```bash
python3 tools/content_factory.py --force
```

输出目录：

```text
content_factory/packages/
```

每个选题会生成：

- `mother.md`: 母稿包
- `wechat.md`: 公众号长文
- `douyin.md`: 抖音口播脚本
- `xiaohongshu.md`: 小红书图文页文案
- `zhihu.md`: 知乎回答草稿
- `cover_prompt.txt`: 封面生成提示词
- `risk_report.json`: 风险闸门报告
- `package.json`: 内容包元数据

## 文风目标

新版默认不是第三人称分析稿，而是第一人称碎碎念投稿体：

- 用“我”写，像读者自己讲。
- 先写工资、孩子、家务、药费、人情、买菜这些生活细节。
- 允许翻旧账、跑题、没那么讲逻辑，像人在吐槽，不像编辑讲课。
- 可以用 `NPD`、`甩大锅`、`背锅`、`怨妇圣体`、`真服了` 这类网络口语；`NPD` 只当比喻，不做医学诊断。
- 少写抽象词，不写“很多女性”“结构拆解”“识别信号”“被看见”这类 AI 腔。
- `risk_report.json` 会额外生成 `voice` 检查，标记第一人称密度、第三视角、AI 腔词和吐槽口语。

更细的语气规则见 [voice_research.md](/Users/nicole/Documents/GitHub/GIRLPOWER/content_factory/voice_research.md)。

## 只生成指定选题

```bash
python3 tools/content_factory.py --only-id T001,T002 --force
```

## 只生成前 N 个选题

```bash
python3 tools/content_factory.py --limit 3 --force
```

## 从真实素材生成

素材文件是 JSONL，每行一条来信/评论/私信，格式见 [inbox/README.md](/Users/nicole/Documents/GitHub/GIRLPOWER/content_factory/inbox/README.md)。

```bash
python3 tools/content_factory.py \
  --materials content_factory/inbox/sample_materials.jsonl \
  --out-dir content_factory/packages_inbox \
  --force
```

脚本会做基础脱敏，并把素材匹配到最接近的种子选题，再生成四个平台内容包。

## 使用 LLM 改写

默认是离线模板生成。要让模型把内容写得更像人，打开 `--llm`：

```bash
export DEEPSEEK_API_KEY="..."

python3 tools/content_factory.py \
  --materials content_factory/inbox/sample_materials.jsonl \
  --out-dir content_factory/packages_inbox_llm \
  --llm \
  --force
```

默认模型是 `deepseek-chat`，默认地址是 `https://api.deepseek.com/v1`。兼容变量：

- `DEEPSEEK_API_KEY`，优先读取。
- `OPENAI_API_KEY`，作为 OpenAI-compatible 兼容兜底。
- `DEEPSEEK_MODEL` / `OPENAI_MODEL`，覆盖模型名。
- `DEEPSEEK_BASE_URL` / `OPENAI_BASE_URL`，覆盖接口地址。

LLM 输出会被重新跑风险闸门。如果命中禁词、指令词或绝对化表达，脚本会带着失败原因自动重写，默认最多 3 次。

## 使用 MiniMax 生成封面和口播

MiniMax Token Plan 需要在平台里创建 Token Plan Key，脚本读取 `MINIMAX_API_KEY`。

```bash
export MINIMAX_API_KEY="..."
```

给指定内容包生成 16:9 封面图：

```bash
python3 tools/content_factory.py --only-id T001 --minimax-cover
```

输出文件：

- `cover_minimax.png`: MiniMax 生成的封面图。
- `minimax_cover_result.json`: 请求元数据，已省略大体积 base64。

给抖音口播脚本生成 MP3：

```bash
python3 tools/content_factory.py --only-id T001 --minimax-tts
```

输出文件：

- `douyin_voice.mp3`: 口播音频。
- `minimax_tts_result.json`: 请求元数据，已省略大体积音频 hex。

常用覆盖项：

```bash
export MINIMAX_IMAGE_MODEL="image-01"
export MINIMAX_TTS_MODEL="speech-2.8-turbo"
export MINIMAX_VOICE_ID="Chinese (Mandarin)_Warm_Bestie"
export MINIMAX_LANGUAGE_BOOST="Chinese"
```

一次生成文案、封面和口播：

```bash
DEEPSEEK_API_KEY="..." MINIMAX_API_KEY="..." python3 tools/content_factory.py \
  --only-id T001 \
  --llm \
  --minimax-cover \
  --minimax-tts \
  --force
```

## 公众号草稿 API

脚本只支持创建草稿，不自动发布。

需要环境变量：

```bash
export WECHAT_APPID="..."
export WECHAT_SECRET="..."
export WECHAT_THUMB_MEDIA_ID="..."
export WECHAT_AUTHOR="她不是问题"
```

执行：

```bash
python3 tools/content_factory.py --only-id T001 --force --push-wechat-draft
```

说明：

- `WECHAT_THUMB_MEDIA_ID` 是公众号素材库里的封面图 media_id。
- 小红书、知乎默认只生成待发布包，不做未经确认的自动发布。
- 抖音需要申请官方发布权限后再接上传/发布适配器。

## 风险判断

`risk_report.json` 会给每个平台打状态：

- `ready`: 内容层面可进入发布或草稿流程。
- `needs_review`: 需要人工复核，常见于小红书/知乎手动发布包。
- `blocked`: 命中硬禁词或 EIGS 过高，不应发布。
