# Inbox

这里放真实素材 JSONL。每一行是一条匿名来信、评论或私信。

字段：

- `id`: 素材 ID。
- `source`: 来源，例如 `comment`、`dm`、`form`。
- `text`: 原始文本。脚本会做基础脱敏，但敏感素材仍建议先人工清理。
- `tags`: 可选标签，用于匹配选题。

示例：

```json
{"id":"M001","source":"form","text":"我想买一件两百多的衣服，付款前还要想怎么解释。","tags":["钱","可支配收入"]}
```

生成方式：

```bash
python3 tools/content_factory.py --materials content_factory/inbox/sample_materials.jsonl --force
```

使用 LLM 改写：

```bash
OPENAI_API_KEY="..." python3 tools/content_factory.py --materials content_factory/inbox/sample_materials.jsonl --llm --force
```
