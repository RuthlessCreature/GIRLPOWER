# Project Updates

## 2026-05-08

- Moved GIRLPOWER documentation into the real Obsidian vault at `/Users/nicole/Documents/GitHub/Obsidian/GIRLPOWER`.
- Added `/Users/nicole/Documents/GitHub/Obsidian/GIRLPOWER/00_HOME.md` as the main dashboard.
- Added Obsidian MOC notes inside the external vault for:
  - content factory overview
  - topic index
  - generated package index
  - platform/API strategy
  - automation command manual
  - risk gate
  - inbox and redaction workflow
  - GTM and growth ideas
  - project log
- Added reusable Obsidian templates for topic cards, material cards, package retrospectives, and publishing records.
- Added `tools/build_obsidian_vault.py` to copy related source documents into the external vault and regenerate Obsidian indexes from topic seeds and package manifests.
- Trimmed the Obsidian mirror to new-generation project docs only; old articles, old cover prompts, and prior-generation docs are excluded and cleaned from the vault.
- Changed the content voice from third-person analysis to first-person reader-submission style.
- Added voice-quality checks to `risk_report.json` for first-person density, third-person leakage, and AI-flavored abstract phrases.
- Updated the content OS and Obsidian project docs to require bottom-layer, everyday-life detail before analysis.
- Reworked WeChat output into first-person messy rant/submission style with翻旧账, `NPD` as a non-diagnostic slang metaphor, `甩大锅`, `背锅`, and `怨妇圣体` style vocabulary.
- Tightened voice checks so generated drafts without real rant/slang markers are marked `needs_rewrite`.
- Added `content_factory/voice_research.md` based on public examples of full-time mothers and homemakers discussing money, childcare, household labor, and loss of spending/speaking power.

## 2026-05-07

- Added `content_factory/content_os.md` as the concise operating system for automated content generation.
- Added `content_factory/topics_seed.jsonl` with 30 high-value seed topics across money, caregiving, family boundaries, emotional labor, career interruption, body shame, and private-domain carrying topics.
- Added `tools/content_factory.py` to generate multi-platform content packages:
  - WeChat long article
  - Douyin short video script
  - Xiaohongshu card-copy package
  - Zhihu answer draft
  - cover prompt
  - risk report
  - package metadata
- Added WeChat draft API support with environment-based credentials and `--push-wechat-draft`.
- Generated 30 package directories under `content_factory/packages`.
- Verified all WeChat and Douyin outputs are content-ready; Xiaohongshu and Zhihu remain manual-review packages by platform policy.
- Added inbox/material support through `--materials`, including basic redaction and topic matching.
- Added `--llm` OpenAI-compatible generation with JSON output parsing, retry feedback, and post-generation risk scanning.
- Added sample inbox materials and generated `content_factory/packages_inbox` for local verification.
- Changed LLM defaults to prefer `DEEPSEEK_API_KEY`, `DEEPSEEK_MODEL`, and `DEEPSEEK_BASE_URL`, while keeping OpenAI-compatible fallbacks.
- Added MiniMax asset generation:
  - `--minimax-cover` saves `cover_minimax.png` from `image-01`.
  - `--minimax-tts` saves `douyin_voice.mp3` from `t2a_v2`.
  - `MINIMAX_API_KEY` / `--minimax-api-key` controls MiniMax auth.
