from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import os
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import requests
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter


@dataclass(frozen=True)
class Topic:
    major_idx: int
    major_name: str
    minor_idx: int
    minor_title: str
    focus: str
    eigs: int | None

    @property
    def topic_id(self) -> str:
        return f"{self.major_idx:03d}-{self.minor_idx:02d}"


_RE_MAJOR = re.compile(r"^##\s+大题材\s+(\d+)[：:]\s*(.+?)\s*$")
_RE_ITEM = re.compile(r"^(\d+)\.\s*小题材标题：\s*(.*)\s*$")
_RE_BELONG = re.compile(r"^\s*-\s*所属大题材：\s*(.*)\s*$")
_RE_FOCUS = re.compile(r"^\s*-\s*讨论重点：\s*(.*)\s*$")
_RE_EIGS = re.compile(r"^\s*-\s*对应情绪等级（EIGS）：\s*EIGS\s*Level\s*(\d+)\s*$", re.I)


def _append_continuation(existing: str, continuation: str) -> str:
    continuation = continuation.strip()
    if not continuation:
        return existing
    existing = existing.rstrip()
    if not existing:
        return continuation
    if (
        existing[-1].isascii()
        and existing[-1].isalnum()
        and continuation[0].isascii()
        and continuation[0].isalnum()
    ):
        return f"{existing} {continuation}"
    return f"{existing}{continuation}"


def parse_minor_fields(path: Path) -> list[Topic]:
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()

    major_idx: int | None = None
    major_name: str | None = None

    current_minor_idx: int | None = None
    current_minor_title: str | None = None
    current_focus: str | None = None
    current_eigs: int | None = None
    last_field: str | None = None  # minor_title | focus | belong_major (unused)

    topics: list[Topic] = []

    def finalize_current() -> None:
        nonlocal current_minor_idx, current_minor_title, current_focus, current_eigs, last_field
        if current_minor_idx is None:
            return
        if major_idx is None or major_name is None:
            raise ValueError(
                f"Found minor topic {current_minor_idx} before any major header in {path}"
            )
        topics.append(
            Topic(
                major_idx=major_idx,
                major_name=major_name,
                minor_idx=current_minor_idx,
                minor_title=(current_minor_title or "").strip(),
                focus=(current_focus or "").strip(),
                eigs=current_eigs,
            )
        )
        current_minor_idx = None
        current_minor_title = None
        current_focus = None
        current_eigs = None
        last_field = None

    for line in lines:
        m = _RE_MAJOR.match(line)
        if m:
            finalize_current()
            major_idx = int(m.group(1))
            major_name = m.group(2).strip()
            last_field = None
            continue

        m = _RE_ITEM.match(line)
        if m:
            finalize_current()
            current_minor_idx = int(m.group(1))
            current_minor_title = m.group(2).strip()
            current_focus = ""
            current_eigs = None
            last_field = "minor_title"
            continue

        if current_minor_idx is None:
            continue

        m = _RE_BELONG.match(line)
        if m:
            last_field = "belong_major"
            continue

        m = _RE_FOCUS.match(line)
        if m:
            current_focus = m.group(1).strip()
            last_field = "focus"
            continue

        m = _RE_EIGS.match(line)
        if m:
            current_eigs = int(m.group(1))
            last_field = None
            continue

        if last_field == "minor_title" and current_minor_title is not None:
            current_minor_title = _append_continuation(current_minor_title, line)
        elif last_field == "focus" and current_focus is not None:
            current_focus = _append_continuation(current_focus, line)

    finalize_current()
    return topics


def _topic_seed(topic: Topic) -> int:
    digest = hashlib.sha256(topic.topic_id.encode("utf-8")).hexdigest()
    return int(digest[:16], 16)


def _extract_scene(topic: Topic) -> str:
    focus = (topic.focus or "").strip()
    m = re.search(r"[「『](.+?)[」』]", focus)
    if m:
        return m.group(1).strip()
    return topic.minor_title.split("｜", 1)[0].strip()


def _pick_emotion_word(scene: str) -> str:
    candidates = [
        "委屈",
        "失落",
        "麻木",
        "心冷",
        "紧张",
        "羞耻",
        "疲惫",
        "空",
        "迟钝",
        "烦",
    ]
    for w in candidates:
        if w in scene:
            return w
    return "低落"


def _extract_clue(topic: Topic) -> str | None:
    # Minor titles are often like: "...｜信息差的线索"
    if "｜" not in topic.minor_title:
        return None
    clue = topic.minor_title.split("｜", 1)[1].strip()
    clue = re.sub(r"的?线索$", "", clue)
    clue = clue.replace("线索", "").strip()
    return clue or None


def _sanitize_subject_text(text: str) -> str:
    text = re.sub(r"\s+", " ", (text or "")).strip()
    # Avoid explicit identity labels while keeping meaning.
    replacements = {
        "老公": "伴侣",
        "丈夫": "伴侣",
        "婆婆": "长辈",
        "公婆": "长辈",
        "公公": "长辈",
        "岳母": "长辈",
        "岳父": "长辈",
    }
    for k, v in replacements.items():
        text = text.replace(k, v)
    return text.strip()


def _pick_motif(scene: str) -> str:
    mapping = [
        ("电梯", "elevator"),
        ("床头柜", "bedside"),
        ("关灯", "night"),
        ("已读不回", "chat"),
        ("消息", "chat"),
        ("截图", "screen"),
        ("清单", "paper"),
        ("账单", "paper"),
        ("收银台", "market"),
        ("超市", "market"),
        ("洗洁精", "kitchen"),
        ("门", "door"),
        ("夜里", "night"),
        ("深夜", "night"),
        ("凌晨", "night"),
        ("清晨", "morning"),
    ]
    for k, v in mapping:
        if k in scene:
            return v
    return "abstract"


def build_prompt(topic: Topic, eigs_level: int) -> str:
    scene = _extract_scene(topic)
    emotion = _pick_emotion_word(scene)
    motif = _pick_motif(scene)
    clue = _extract_clue(topic) or ""
    major_name = _sanitize_subject_text(topic.major_name)
    minor_title = _sanitize_subject_text(topic.minor_title)
    focus_text = _sanitize_subject_text(topic.focus)
    scene_text = _sanitize_subject_text(scene)

    motif_phrases = {
        "elevator": "狭窄垂直空间、金属门缝的几何构图、柔和冷光",
        "bedside": "床头柜静物的留白构图、暖色灯晕、安静室内角落",
        "chat": "抽象手机界面轮廓、无文字的对话气泡形状、灰蓝留白",
        "screen": "半透明矩形叠层、屏幕光晕、信息的雾化感（无文字）",
        "paper": "纸张/票据的几何叠层、柔和折痕质感、低对比",
        "market": "收银台与物品轮廓的抽象色块、浅色空间感、安静秩序",
        "kitchen": "水面与泡沫的抽象圆形光斑、浅绿与奶油白、柔和湿润质感",
        "door": "门框与走廊的几何线条、柔和阴影、空间深度",
        "night": "夜色室内的深浅渐变、柔软阴影、低饱和蓝紫",
        "morning": "清晨室内的浅色光带、柔和暖灰、呼吸感留白",
        "abstract": "柔和渐变背景、半透明色块与雾化圆形、空间感留白",
    }

    motif_desc = motif_phrases.get(motif, motif_phrases["abstract"])
    clue_visuals = {
        "信息差": "两层半透明色块轻微错位，边缘柔化，像看不见的间隔",
        "自责机制": "镜面般的柔光反射与重复轮廓，轻微回声感",
        "道德化评价": "细密网格或刻度阴影投在留白上，规则感克制出现",
        "羞耻感": "小而低饱和的物件被大面积留白包围，边缘更软更轻",
        "定义权": "细线框定的画面边界与留白，像被温柔地“定格”",
        "解释权": "一束柔光照亮局部，其余部分雾化，表达像被轻轻遮住",
        "沉默成本": "长走廊式的空间纵深与延伸阴影，安静但不压迫",
        "边界稀释": "边缘渐隐的色块与模糊线条，形状像被慢慢溶解",
        "默认分工": "便签/纸片的几何轮廓叠放（无任何字），轻微倾斜",
        "价值感": "轻微的重心偏移与不对称留白，像价值被悄悄挪走",
        "信任折损": "几乎看不见的细裂纹纹理或断裂光斑，克制呈现",
        "修复缺失": "未完全拼合的抽象形状边缘，留下温柔的缺口",
    }
    structure_desc = clue_visuals.get(clue, "半透明叠层与柔和边缘，结构感若隐若现")

    # Soft palettes by emotion (all low-saturation, low-contrast)
    palettes = {
        "委屈": "奶油白、雾粉、暖灰",
        "失落": "雾蓝、浅灰紫、米白",
        "麻木": "浅灰蓝、雾白、淡鼠尾草绿",
        "心冷": "低饱和蓝灰、雾紫、冷白",
        "紧张": "浅青灰、雾蓝、象牙白",
        "羞耻": "雾玫瑰、浅褐灰、米白",
        "疲惫": "暖灰、米白、浅砂色",
        "空": "极浅薄荷绿、雾白、淡灰",
        "迟钝": "淡灰紫、雾白、浅蓝灰",
        "烦": "浅橄榄灰、雾白、淡米色",
        "低落": "雾蓝灰、浅薰衣草、米白",
    }
    palette_desc = palettes.get(emotion, palettes["低落"])

    intensity_desc = {
        1: "情绪极轻，空气感强，阴影更淡",
        2: "情绪中低，柔和承接，阴影轻",
        3: "情绪更清晰但保持克制，阴影略加深",
        4: "轮廓更明确但不强对比，情绪被稳稳托住",
    }.get(eigs_level, "情绪中低，克制表达")

    scene_tags = {
        "elevator": "狭窄电梯空间的几何感",
        "bedside": "床头柜与室内角落的静物感",
        "chat": "手机聊天界面的抽象轮廓",
        "screen": "屏幕光晕与信息叠层的空间感",
        "paper": "票据/纸张叠层的静物构图",
        "market": "收银台附近的静物与秩序感",
        "kitchen": "厨房台面与水汽泡沫的抽象质感",
        "door": "门框/走廊的空间深度",
        "night": "夜色室内的低饱和渐变",
        "morning": "清晨室内的浅色光带",
        "abstract": "抽象空间与留白",
    }
    scene_tag = scene_tags.get(motif, scene_tags["abstract"])
    subject = (
        f"主题主体：大题材{topic.major_idx}《{major_name}》；"
        f"小题材{topic.minor_idx:02d}《{minor_title}》；"
        f"相关内容：{scene_text}；讨论重点：{focus_text}。"
    )
    return (
        subject
        + "极简抽象插画，油画质感，柔和低对比，女性视角，安静被理解的氛围。"
        + f"画面元素：{motif_desc}；{structure_desc}。"
        + f"场景感：{scene_tag}（无人物）。"
        + f"情绪：{emotion}，{intensity_desc}。"
        + f"色调：{palette_desc}，低饱和、低对比，留白充足。"
        + "质感：轻微颗粒、画布纹理、柔软笔触、雾化边缘。"
        + "no text, no letters, no watermark, no people, no men, no faces, no conflict, no violence."
    )


_PALETTE = [
    (242, 217, 229),  # soft pink
    (235, 227, 248),  # lavender
    (210, 232, 239),  # pale blue
    (213, 233, 217),  # sage
    (245, 232, 210),  # beige
    (240, 240, 236),  # warm white
    (223, 228, 238),  # cool gray
]


def _blend(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    return (
        int(a[0] * (1 - t) + b[0] * t),
        int(a[1] * (1 - t) + b[1] * t),
        int(a[2] * (1 - t) + b[2] * t),
    )


def _make_linear_gradient(size: tuple[int, int], c1: tuple[int, int, int], c2: tuple[int, int, int]) -> Image.Image:
    w, h = size
    base = Image.new("RGB", (w, h), c1)
    px = base.load()
    for y in range(h):
        t = y / max(h - 1, 1)
        c = _blend(c1, c2, t)
        for x in range(w):
            px[x, y] = c
    return base


def _paste_rotated(overlay: Image.Image, shape: Image.Image, x: int, y: int, angle: float) -> None:
    rotated = shape.rotate(angle, resample=Image.BICUBIC, expand=True)
    overlay.alpha_composite(rotated, (x - rotated.size[0] // 2, y - rotated.size[1] // 2))


def _draw_motif_shapes(
    overlay: Image.Image,
    rng_seed: int,
    motif: str,
    eigs_level: int,
    colors: list[tuple[int, int, int]],
) -> None:
    import random

    rng = random.Random(rng_seed)
    w, h = overlay.size
    draw = ImageDraw.Draw(overlay)

    alpha_base = {1: 40, 2: 60, 3: 80, 4: 95}.get(eigs_level, 60)
    blur_radius = {1: 10, 2: 14, 3: 18, 4: 22}.get(eigs_level, 14)

    def pick_color(a: int) -> tuple[int, int, int, int]:
        c = colors[rng.randrange(len(colors))]
        return (c[0], c[1], c[2], a)

    if motif in {"chat", "screen"}:
        count = {1: 2, 2: 3, 3: 4, 4: 4}.get(eigs_level, 3)
        for i in range(count):
            bw = rng.randint(int(w * 0.18), int(w * 0.35))
            bh = rng.randint(int(h * 0.12), int(h * 0.22))
            x = rng.randint(int(w * 0.12), int(w * 0.88))
            y = rng.randint(int(h * 0.2), int(h * 0.8))
            r = min(bw, bh) // 4
            fill = pick_color(alpha_base + rng.randint(-10, 20))
            draw.rounded_rectangle([x - bw // 2, y - bh // 2, x + bw // 2, y + bh // 2], radius=r, fill=fill)
            if motif == "screen" and i == 0:
                # a soft glow stripe
                sw = int(bw * 0.9)
                sh = max(1, int(bh * 0.15))
                glow = Image.new("RGBA", (sw, sh), pick_color(35))
                _paste_rotated(overlay, glow, x, y - bh // 4, angle=rng.uniform(-8, 8))

    elif motif == "elevator":
        # vertical panels + a thin light seam
        panels = 3
        for _ in range(panels):
            pw = rng.randint(int(w * 0.08), int(w * 0.16))
            ph = rng.randint(int(h * 0.7), int(h * 0.95))
            x = rng.randint(int(w * 0.15), int(w * 0.85))
            y = h // 2
            rect = Image.new("RGBA", (pw, ph), pick_color(alpha_base + rng.randint(-10, 15)))
            rect = rect.filter(ImageFilter.GaussianBlur(radius=blur_radius))
            _paste_rotated(overlay, rect, x, y, angle=rng.uniform(-3, 3))
        seam = Image.new("RGBA", (max(1, int(w * 0.01)), int(h * 0.9)), (255, 255, 255, 22))
        seam = seam.filter(ImageFilter.GaussianBlur(radius=blur_radius))
        _paste_rotated(overlay, seam, w // 2 + rng.randint(-20, 20), h // 2, angle=0)

    elif motif in {"paper", "market", "door"}:
        count = {1: 2, 2: 3, 3: 4, 4: 4}.get(eigs_level, 3)
        for _ in range(count):
            pw = rng.randint(int(w * 0.2), int(w * 0.45))
            ph = rng.randint(int(h * 0.18), int(h * 0.4))
            x = rng.randint(int(w * 0.15), int(w * 0.85))
            y = rng.randint(int(h * 0.25), int(h * 0.8))
            rect = Image.new("RGBA", (pw, ph), pick_color(alpha_base + rng.randint(-15, 20)))
            rect = rect.filter(ImageFilter.GaussianBlur(radius=blur_radius))
            _paste_rotated(overlay, rect, x, y, angle=rng.uniform(-10, 10))
        if motif == "door":
            frame = Image.new("RGBA", (int(w * 0.85), int(h * 0.75)), (0, 0, 0, 0))
            d2 = ImageDraw.Draw(frame)
            d2.rounded_rectangle(
                [0, 0, frame.size[0], frame.size[1]],
                radius=18,
                outline=(255, 255, 255, 20),
                width=3,
            )
            frame = frame.filter(ImageFilter.GaussianBlur(radius=blur_radius))
            overlay.alpha_composite(frame, (int(w * 0.07), int(h * 0.12)))

    elif motif in {"kitchen", "bedside", "night", "morning"}:
        # soft blobs + one focus light spot
        blob_count = {1: 2, 2: 3, 3: 4, 4: 4}.get(eigs_level, 3)
        for _ in range(blob_count):
            r = rng.randint(int(min(w, h) * 0.18), int(min(w, h) * 0.45))
            x = rng.randint(-r // 3, w + r // 3)
            y = rng.randint(-r // 3, h + r // 3)
            fill = pick_color(alpha_base + rng.randint(-10, 25))
            draw.ellipse([x - r, y - r, x + r, y + r], fill=fill)
        # light spot
        lr = rng.randint(int(min(w, h) * 0.22), int(min(w, h) * 0.5))
        lx = rng.randint(int(w * 0.25), int(w * 0.75))
        ly = rng.randint(int(h * 0.2), int(h * 0.8))
        draw.ellipse([lx - lr, ly - lr, lx + lr, ly + lr], fill=(255, 255, 255, 18))

    else:
        # abstract default: a few blurred blobs
        blob_count = {1: 2, 2: 3, 3: 4, 4: 4}.get(eigs_level, 3)
        for _ in range(blob_count):
            r = rng.randint(int(min(w, h) * 0.2), int(min(w, h) * 0.48))
            x = rng.randint(-r // 4, w + r // 4)
            y = rng.randint(-r // 4, h + r // 4)
            fill = pick_color(alpha_base + rng.randint(-10, 25))
            draw.ellipse([x - r, y - r, x + r, y + r], fill=fill)

    # global soften
    softened = overlay.filter(ImageFilter.GaussianBlur(radius=blur_radius))
    overlay.paste(softened)


def generate_cover_image(topic: Topic, width: int, height: int) -> Image.Image:
    import random

    rng = random.Random(_topic_seed(topic))
    eigs_level = topic.eigs or 2
    scene = _extract_scene(topic)
    motif = _pick_motif(scene)

    c1 = _PALETTE[rng.randrange(len(_PALETTE))]
    c2 = _PALETTE[rng.randrange(len(_PALETTE))]
    if c2 == c1:
        c2 = _PALETTE[(rng.randrange(len(_PALETTE)) + 1) % len(_PALETTE)]

    base = _make_linear_gradient((width, height), c1, c2).convert("RGBA")
    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))

    colors = [c1, c2, _PALETTE[rng.randrange(len(_PALETTE))]]
    _draw_motif_shapes(overlay, rng_seed=_topic_seed(topic) ^ 0xA5A5, motif=motif, eigs_level=eigs_level, colors=colors)
    img = Image.alpha_composite(base, overlay)

    # subtle grain
    noise = Image.effect_noise((width, height), 18).convert("L")
    noise = ImageEnhance.Contrast(noise).enhance(0.45)
    noise = ImageEnhance.Brightness(noise).enhance(1.1)
    grain = Image.merge("RGBA", (noise, noise, noise, noise.point(lambda p: int(p * 0.08))))
    img = Image.alpha_composite(img, grain)

    # slight oil-paint softness
    img = img.filter(ImageFilter.GaussianBlur(radius=0.6))

    # match EIGS by subtle saturation/contrast
    sat = {1: 0.85, 2: 0.92, 3: 1.0, 4: 1.05}.get(eigs_level, 0.92)
    con = {1: 0.92, 2: 0.95, 3: 1.0, 4: 1.04}.get(eigs_level, 0.95)
    img = ImageEnhance.Color(img).enhance(sat)
    img = ImageEnhance.Contrast(img).enhance(con)

    return img.convert("RGB")


def _cover_path(out_dir: Path, topic: Topic) -> Path:
    return out_dir / f"大题材{topic.major_idx}_小题材{topic.minor_idx:02d}.png"


def _prompt_path(out_dir: Path, topic: Topic) -> Path:
    return out_dir / f"大题材{topic.major_idx}_小题材{topic.minor_idx:02d}.txt"


def write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8", newline="\n")


def write_progress_file(out_dir: Path, generated_count: int, last_row: dict[str, Any]) -> None:
    try:
        progress = {
            "generated_count": generated_count,
            "last_topic_id": last_row.get("topic_id"),
            "last_major_idx": last_row.get("major_idx"),
            "last_minor_idx": last_row.get("minor_idx"),
            "last_path": last_row.get("path"),
            "updated_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime()),
        }
        write_text(out_dir / "progress.json", json.dumps(progress, ensure_ascii=False, indent=2) + "\n")
    except Exception:
        return


class OpenAIImagesClient:
    def __init__(self, api_key: str, base_url: str, timeout_s: int) -> None:
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._timeout_s = timeout_s

    def list_models(self) -> list[dict[str, Any]]:
        url = f"{self._base_url}/models"
        headers = {"Authorization": f"Bearer {self._api_key}"}
        resp = requests.get(url, headers=headers, timeout=self._timeout_s)
        resp.raise_for_status()
        data = resp.json()
        items = data.get("data")
        if isinstance(items, list):
            return [x for x in items if isinstance(x, dict)]
        return []

    def generate_image_bytes(self, prompt: str, model: str, size: str, quality: str) -> bytes:
        url = f"{self._base_url}/images/generations"
        headers = {"Authorization": f"Bearer {self._api_key}"}
        payload: dict[str, Any] = {
            "model": model,
            "prompt": prompt,
            "n": 1,
            "size": size,
            "response_format": "b64_json",
        }
        if quality:
            payload["quality"] = quality
        resp = requests.post(url, headers=headers, json=payload, timeout=self._timeout_s)
        resp.raise_for_status()
        data = resp.json()
        item = (data.get("data") or [{}])[0]
        if not isinstance(item, dict):
            raise ValueError("unexpected image response: data[0] is not an object")
        b64 = item.get("b64_json") or item.get("b64") or item.get("base64")
        if isinstance(b64, str) and b64.strip():
            return base64.b64decode(b64)
        url_val = item.get("url")
        if isinstance(url_val, str) and url_val.strip():
            img_resp = requests.get(url_val, timeout=self._timeout_s)
            img_resp.raise_for_status()
            return img_resp.content
        raise ValueError("unexpected image response: missing b64_json/url")


class OpenAIChatClient:
    def __init__(self, api_key: str, base_url: str, timeout_s: int) -> None:
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._timeout_s = timeout_s

    def generate(self, messages: list[dict[str, str]], model: str, temperature: float, max_tokens: int) -> str:
        url = f"{self._base_url}/chat/completions"
        headers = {"Authorization": f"Bearer {self._api_key}"}
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        resp = requests.post(url, headers=headers, json=payload, timeout=self._timeout_s)
        resp.raise_for_status()
        data = resp.json()
        content = ((data.get("choices") or [{}])[0].get("message") or {}).get("content")
        if not isinstance(content, str):
            raise ValueError("unexpected chat response: missing choices[0].message.content")
        return content.strip()


def generate_prompt_via_chat(topic: Topic, eigs_level: int, client: OpenAIChatClient, model: str, temperature: float, max_tokens: int) -> str:
    scene = _extract_scene(topic)
    emotion = _pick_emotion_word(scene)
    major_name = topic.major_name.strip()
    minor_title = topic.minor_title.strip()
    focus = (topic.focus or "").strip()

    system = (
        "你是一个为公众号文章生成封面“图片生成提示词”的提示词工程师。\n"
        "风格统一：极简、克制、女性友好；偏抽象、情绪化、空间感；油画感插画。\n"
        "硬性规则：\n"
        "- 不包含任何文字/标语/水印\n"
        "- 不出现男性、不出现对立人物、没有冲突/暴力画面\n"
        "- 不出现具体人物身份（如老公、婆婆、丈夫等）\n"
        "- 只输出一段提示词（不要解释，不要列表，不要Markdown）\n"
        "输出语言：中文为主，可夹少量英文风格词，但不要出现引号里的对话内容。\n"
        "整体感觉：安静、被理解、情绪被承接，而不是被放大。"
    )

    major_name_safe = _sanitize_subject_text(major_name)
    minor_title_safe = _sanitize_subject_text(minor_title)
    focus_safe = _sanitize_subject_text(focus)
    scene_safe = _sanitize_subject_text(scene)

    user = (
        "请为以下小题材生成一段图片生成提示词（用于生成公众号封面）：\n"
        f"- 大题材：{major_name_safe}\n"
        f"- 小题材：{minor_title_safe}\n"
        f"- 讨论重点：{focus_safe}\n"
        f"- 参考场景：{scene_safe}\n"
        f"- 核心情绪：{emotion}\n"
        f"- 情绪等级：EIGS Level {eigs_level}\n\n"
        "格式要求：\n"
        "1) 开头必须包含：主题主体（大题材+小题材+讨论重点），用一句话写清楚，但不要出现具体人物身份词\n"
        "2) 再以“极简抽象插画，油画质感，柔和低对比”开头进入画面描述\n"
        "2) 给出画面元素/构图/空间感/光线/色调（柔和不强对比）\n"
        "3) 明确负面约束：no text, no people, no men, no conflict（可用英文短语）\n"
        "4) 不要直接复述“场景/讨论重点”的原句，不要出现人物身份词\n"
    )

    prompt = client.generate(
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
        model=model,
        temperature=temperature,
        max_tokens=max_tokens,
    )
    prompt = re.sub(r"\s+", " ", prompt).strip()
    # Defensive cleanup for hard constraints.
    banned = ["老公", "婆婆", "丈夫", "男人", "男性", "对立", "冲突", "暴力", "打", "骂"]
    for w in banned:
        prompt = prompt.replace(w, "")
    prompt = re.sub(r"\s{2,}", " ", prompt).strip(" -，,")
    return prompt


def fit_cover_image(img: Image.Image, width: int, height: int) -> Image.Image:
    img = img.convert("RGB")
    src_w, src_h = img.size
    if src_w <= 0 or src_h <= 0:
        raise ValueError("invalid source image size")
    scale = max(width / src_w, height / src_h)
    new_w = max(1, int(round(src_w * scale)))
    new_h = max(1, int(round(src_h * scale)))
    img = img.resize((new_w, new_h), resample=Image.LANCZOS)
    left = max(0, (new_w - width) // 2)
    top = max(0, (new_h - height) // 2)
    return img.crop((left, top, left + width, top + height))


def load_topics_from_articles_manifest(manifest_path: Path, all_topics: list[Topic]) -> list[Topic]:
    if not manifest_path.exists():
        raise FileNotFoundError(f"Articles manifest not found: {manifest_path}")
    wanted_ids: list[str] = []
    for line in manifest_path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(row, dict) and row.get("topic_id"):
            wanted_ids.append(str(row["topic_id"]))
    topic_by_id = {t.topic_id: t for t in all_topics}
    result: list[Topic] = []
    for tid in wanted_ids:
        t = topic_by_id.get(tid)
        if t is not None:
            result.append(t)
    return result


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        description="Generate abstract WeChat cover images and prompts for each minor topic."
    )
    parser.add_argument("--minor-fields", default="minor_fields.md", type=Path)
    parser.add_argument("--out-dir", default="covers", type=Path)
    parser.add_argument("--articles-manifest", default=Path("articles/manifest.jsonl"), type=Path)
    parser.add_argument(
        "--from-articles",
        action="store_true",
        help="Only generate covers for topics listed in --articles-manifest (keeps the same order).",
    )
    parser.add_argument("--width", type=int, default=900)
    parser.add_argument("--height", type=int, default=383)
    parser.add_argument("--model", default=os.getenv("OPENAI_IMAGE_MODEL", "").strip())
    parser.add_argument("--base-url", default=os.getenv("OPENAI_BASE_URL", "https://api.deepseek.com/v1").strip())
    parser.add_argument("--api-key", default=os.getenv("OPENAI_API_KEY", "").strip())
    parser.add_argument("--image-size", default=os.getenv("OPENAI_IMAGE_SIZE", "1792x1024").strip())
    parser.add_argument("--quality", default=os.getenv("OPENAI_IMAGE_QUALITY", "").strip())
    parser.add_argument("--timeout", type=int, default=120)
    parser.add_argument("--dry-run", action="store_true", help="Do not call any image API; generate local placeholders.")
    parser.add_argument("--list-models", action="store_true", help="List available models and exit.")
    parser.add_argument(
        "--prompt-model",
        default=os.getenv("OPENAI_PROMPT_MODEL", os.getenv("OPENAI_MODEL", "deepseek-chat")).strip(),
        help="Chat model used to generate prompts (e.g. deepseek-chat).",
    )
    parser.add_argument("--prompt-via-chat", action="store_true", help="Use chat API to generate prompts (recommended).")
    parser.add_argument("--prompt-temperature", type=float, default=0.5)
    parser.add_argument("--prompt-max-tokens", type=int, default=300)
    parser.add_argument("--prompts-only", action="store_true", help="Only write prompts.jsonl and progress.json; do not create PNGs.")
    parser.add_argument(
        "--txt-only",
        action="store_true",
        help="Write one prompt per topic into out_dir/大题材X_小题材YY.txt (for tools like nano banana).",
    )
    parser.add_argument("--limit", type=int, default=0, help="Only generate first N topics (after filters).")
    parser.add_argument("--only-major", type=int, default=0, help="Only generate a specific major index.")
    parser.add_argument("--resume", action="store_true", help="Skip topics that already have output (default).")
    parser.add_argument("--no-resume", action="store_true", help="Do not skip existing outputs.")
    parser.add_argument("--spread-majors", action="store_true", help="When used with --limit, spread across majors first.")
    parser.add_argument("--from-progress", action="store_true", help="Start after out_dir/progress.json last_topic_id.")
    parser.add_argument("--start-after", default="", help="Start after a specific topic_id (e.g. 020-01).")
    parser.add_argument("--strict", action="store_true", help="Fail if any prompt/image generation fails.")
    args = parser.parse_args(argv)

    topics = parse_minor_fields(args.minor_fields)
    if args.from_articles:
        topics = load_topics_from_articles_manifest(args.articles_manifest, topics)
    if args.only_major:
        topics = [t for t in topics if t.major_idx == args.only_major]

    start_after = (args.start_after or "").strip()
    if args.from_progress and not start_after:
        progress_path = args.out_dir / "progress.json"
        if progress_path.exists():
            try:
                progress = json.loads(progress_path.read_text(encoding="utf-8"))
                start_after = str(progress.get("last_topic_id") or "").strip()
            except Exception:
                start_after = ""
    if start_after:
        start_idx: int | None = None
        for i, t in enumerate(topics):
            if t.topic_id == start_after:
                start_idx = i
                break
        if start_idx is None:
            print(f"start-after topic_id not found: {start_after}", file=sys.stderr)
            return 2
        topics = topics[start_idx + 1 :]

    if args.limit and args.limit > 0:
        if args.spread_majors and not args.only_major:
            picked: list[Topic] = []
            seen_major: set[int] = set()
            for t in topics:
                if t.major_idx in seen_major:
                    continue
                picked.append(t)
                seen_major.add(t.major_idx)
                if len(picked) >= args.limit:
                    break
            if len(picked) < args.limit:
                for t in topics:
                    if t in picked:
                        continue
                    picked.append(t)
                    if len(picked) >= args.limit:
                        break
            topics = picked
        else:
            topics = topics[: args.limit]

    resume = args.resume or not args.no_resume
    args.out_dir.mkdir(parents=True, exist_ok=True)
    prompts_path = args.out_dir / "prompts.jsonl"

    prompt_client: OpenAIChatClient | None = None
    image_client: OpenAIImagesClient | None = None
    image_model = args.model
    if args.prompt_via_chat:
        if not args.api_key:
            print("Missing OPENAI_API_KEY (or --api-key).", file=sys.stderr)
            return 2
        prompt_client = OpenAIChatClient(api_key=args.api_key, base_url=args.base_url, timeout_s=args.timeout)

    if not args.dry_run and not args.prompts_only and not args.txt_only:
        if not args.api_key:
            print("Missing OPENAI_API_KEY (or --api-key).", file=sys.stderr)
            return 2
        image_client = OpenAIImagesClient(api_key=args.api_key, base_url=args.base_url, timeout_s=args.timeout)
        if args.list_models:
            for row in image_client.list_models():
                mid = row.get("id")
                if mid:
                    print(mid)
            return 0
        if not image_model:
            try:
                models = [m.get("id") for m in image_client.list_models() if isinstance(m.get("id"), str)]
                candidates = [
                    mid
                    for mid in models
                    if mid
                    and any(k in mid.lower() for k in ("image", "img", "vision", "janus", "sdxl", "stable"))
                ]
                if candidates:
                    image_model = candidates[0]
                    print(f"Auto-selected image model: {image_model}", file=sys.stderr)
            except Exception:
                image_model = ""
        if not image_model:
            print("Missing OPENAI_IMAGE_MODEL (or --model).", file=sys.stderr)
            return 2
    else:
        if args.list_models:
            print("Cannot list image models in --dry-run/--prompts-only mode.", file=sys.stderr)
            return 2

    prompts_count = 0
    if prompts_path.exists():
        with prompts_path.open("r", encoding="utf-8", errors="replace") as f:
            for _ in f:
                prompts_count += 1

    total = len(topics)
    generated = 0
    skipped = 0
    for idx, topic in enumerate(topics, start=1):
        out_path = _cover_path(args.out_dir, topic)
        prompt_txt_path = _prompt_path(args.out_dir, topic)
        if args.txt_only:
            if resume and prompt_txt_path.exists():
                skipped += 1
                continue
        else:
            if resume and out_path.exists():
                skipped += 1
                continue

        eigs_level = topic.eigs or 2
        try:
            if args.prompt_via_chat:
                assert prompt_client is not None
                prompt = generate_prompt_via_chat(
                    topic=topic,
                    eigs_level=eigs_level,
                    client=prompt_client,
                    model=args.prompt_model,
                    temperature=args.prompt_temperature,
                    max_tokens=args.prompt_max_tokens,
                )
            else:
                prompt = build_prompt(topic, eigs_level=eigs_level)
        except Exception as e:
            print(f"[{idx}/{total}] {topic.topic_id} prompt failed: {e}", file=sys.stderr)
            if args.strict:
                return 3
            continue

        if args.prompts_only or args.txt_only:
            row = {
                "topic_id": topic.topic_id,
                "major_idx": topic.major_idx,
                "major_name": topic.major_name,
                "minor_idx": topic.minor_idx,
                "minor_title": topic.minor_title,
                "eigs": eigs_level,
                "image_provider": "none",
                "image_model": "",
                "image_size": "",
                "prompt_provider": "chat" if args.prompt_via_chat else "local",
                "prompt_model": args.prompt_model if args.prompt_via_chat else "",
                "prompt": prompt,
                "path": str(prompt_txt_path if args.txt_only else out_path),
            }
            if args.txt_only:
                write_text(prompt_txt_path, prompt.strip() + "\n")
            if args.prompts_only:
                with prompts_path.open("a", encoding="utf-8", newline="\n") as f:
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")
            prompts_count += 1
            write_progress_file(args.out_dir, prompts_count, row)
            generated += 1
            continue

        try:
            if args.dry_run:
                img = generate_cover_image(topic, width=args.width, height=args.height)
            else:
                assert image_client is not None
                raw = image_client.generate_image_bytes(
                    prompt=prompt, model=image_model, size=args.image_size, quality=args.quality
                )
                img = Image.open(io.BytesIO(raw))
                img = fit_cover_image(img, width=args.width, height=args.height)
            img.save(out_path, format="PNG", optimize=True)
        except Exception as e:
            hint = ""
            if isinstance(e, requests.HTTPError) and getattr(e, "response", None) is not None:
                resp = e.response
                try:
                    url = str(resp.url)
                except Exception:
                    url = ""
                if resp.status_code == 404 and "images/generations" in url:
                    hint = (
                        " (Hint: this API base_url does not expose an OpenAI-compatible image endpoint; "
                        "use --prompts-only or provide an image generation provider.)"
                    )
            print(f"[{idx}/{total}] {topic.topic_id} image failed: {e}{hint}", file=sys.stderr)
            if args.strict:
                return 3
            continue

        row = {
            "topic_id": topic.topic_id,
            "major_idx": topic.major_idx,
            "major_name": topic.major_name,
            "minor_idx": topic.minor_idx,
            "minor_title": topic.minor_title,
            "eigs": eigs_level,
            "image_provider": "local" if args.dry_run else "openai_compatible",
            "image_model": "" if args.dry_run else image_model,
            "image_size": "" if args.dry_run else args.image_size,
            "prompt_provider": "chat" if args.prompt_via_chat else "local",
            "prompt_model": args.prompt_model if args.prompt_via_chat else "",
            "prompt": prompt,
            "path": str(out_path),
        }
        with prompts_path.open("a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

        prompts_count += 1
        write_progress_file(args.out_dir, prompts_count, row)
        generated += 1

    print(f"Done. total={total} generated={generated} skipped={skipped} out_dir={args.out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
