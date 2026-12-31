"""Generate independent Blood Canvas art directions with local Ollama models."""

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from http.client import HTTPConnection, HTTPException
import json
from pathlib import Path
import sys


LAYOUTS = {
    "orbit": "错位叠放的圆形引导视线沿弧线移动",
    "pulse": "渐变高度的竖条构成有节奏的阶梯",
}
PALETTES = {
    "electric": "亮蓝底和青柠绿形成强烈对比",
    "solar": "暖白底衬托橙红图形",
    "forest": "深绿底上的粉色突出柔和轮廓",
    "midnight": "近黑底上的冰蓝图形突出冷光感",
}
SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string", "minLength": 1, "maxLength": 12},
        "layout": {"enum": list(LAYOUTS)},
        "palette": {"enum": list(PALETTES)},
    },
    "required": ["title", "layout", "palette"],
    "additionalProperties": False,
}


FLOW_LIMITS = {"name": 12, "title": 18, "subtitle": 32, "button": 10}
FLOW_SCHEMA = {
    "type": "object",
    "properties": {
        "intent": {"type": "string", "minLength": 1, "maxLength": 40},
        "layout": {"enum": ["hero", "cards"]},
        "palette": {"enum": ["night", "blue", "forest", "ink"]},
        "pages": {
            "type": "array", "minItems": 3, "maxItems": 3,
            "items": {
                "type": "object",
                "properties": {k: {"type": "string", "minLength": 1, "maxLength": n}
                               for k, n in FLOW_LIMITS.items()},
                "required": list(FLOW_LIMITS), "additionalProperties": False,
            },
        },
    },
    "required": ["intent", "layout", "palette", "pages"],
    "additionalProperties": False,
}


def flow_text(value, limit):
    return (isinstance(value, str) and value.strip() and value.isprintable()
            and len(value) <= limit and len(value.encode()) <= limit * 3)


def validate_flow(plan, model):
    if (not isinstance(plan, dict) or set(plan) != set(FLOW_SCHEMA["required"])
            or plan["layout"] not in FLOW_SCHEMA["properties"]["layout"]["enum"]
            or plan["palette"] not in FLOW_SCHEMA["properties"]["palette"]["enum"]
            or not flow_text(plan["intent"], 40)
            or not isinstance(plan["pages"], list) or len(plan["pages"]) != 3):
        raise ValueError("invalid three-page UI plan")
    for page in plan["pages"]:
        if (not isinstance(page, dict) or page.keys() != FLOW_LIMITS.keys()
                or not all(flow_text(page[k], n) for k, n in FLOW_LIMITS.items())):
            raise ValueError("invalid page copy")
    return {**plan, "model": model}


def generate_flow(brief, model, timeout, platform, variant):
    direction = "cards / blue" if variant % 2 else "hero / night"
    prompt = (
        f"为 {platform} 设计三屏可点击原型。只输出 JSON。所有文案沿用需求的语言。优先 {direction}。"
        "intent 用一句简短的话说明设计意图。layout 用 hero 主视觉或 cards 信息卡。"
        "palette 用 night 暗底荧光绿、blue 浅底蓝、forest 浅底绿或 ink 暗底冰蓝。"
        "pages 恰好三页，每页含页面名 name、主标题 title、简短副标题 subtitle 和主按钮 button。"
        "第一、二页主按钮前往下一页，第三页主按钮回到起点。避免复述指令。需求：" + brief
    )
    return request(model, timeout, prompt, FLOW_SCHEMA, 640)


def generate(brief, model, timeout):
    prompt = (
        "Choose a graphic poster direction. Reply only with JSON keys title, layout, palette. "
        "Keep the requested title verbatim, max 12 characters. Choose orbit for flowing "
        "circles or pulse for angular bars. Choose electric for blue and lime, solar for "
        "cream and red, forest for green and pink, midnight for black and ice. Brief: " + brief
    )
    return request(model, timeout, prompt, SCHEMA, 128)


def request(model, timeout, prompt, schema, tokens):
    body = json.dumps({
        "model": model, "prompt": prompt, "stream": False, "format": schema,
        "options": {"temperature": 0.2, "num_predict": tokens, "num_ctx": 4096},
    })
    conn = HTTPConnection("127.0.0.1", 11434, timeout=timeout)
    try:
        conn.request("POST", "/api/generate", body, {"Content-Type": "application/json"})
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError(f"Ollama HTTP {response.status}")
        raw = response.read(65537)
        if len(raw) > 65536:
            raise ValueError("Ollama response exceeds 64 KiB")
        envelope = json.loads(raw)
        if not isinstance(envelope, dict) or not isinstance(envelope.get("response"), str):
            raise ValueError("missing Ollama response")
        return json.loads(envelope["response"])
    finally:
        conn.close()


def validate(direction, model):
    if (not isinstance(direction, dict) or set(direction) != set(SCHEMA["required"])
            or not all(isinstance(value, str) for value in direction.values())):
        raise ValueError("expected only title, layout and palette strings")
    title = direction["title"]
    if (not title.strip() or not title.isprintable() or len(title) > 12
            or len(title.encode("utf-8")) > 36):
        raise ValueError("invalid single-line title")
    layout, palette = direction["layout"], direction["palette"]
    if layout not in LAYOUTS or palette not in PALETTES:
        raise ValueError("unknown layout or palette")
    # Keep metadata outside the model's authority and explain the actual rendered choices.
    rationale = f"{LAYOUTS[layout]}，{PALETTES[palette]}。"
    return {**direction, "model": model, "rationale": rationale}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("brief")
    parser.add_argument("models", nargs="+")
    parser.add_argument("--ui", choices=["mobile", "web"], help="generate a three-page UI plan")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--timeout", type=int, default=60, help="Ollama socket timeout in seconds")
    args = parser.parse_args(argv)
    if not args.brief.strip() or len(args.brief.encode()) > 2048:
        parser.error("brief must contain 1–2048 UTF-8 bytes")
    if args.timeout < 1:
        parser.error("timeout must be positive")
    if any(not m.strip() or not m.isprintable() or len(m.encode()) > 128
           or m.endswith(("-cloud", ":cloud")) for m in args.models):
        parser.error("supply local model names of up to 128 UTF-8 bytes")
    args.out.mkdir(parents=True, exist_ok=True)
    failed = False
    with ThreadPoolExecutor(max_workers=min(4, len(args.models))) as pool:
        jobs = {}
        for i, model in enumerate(args.models, 1):
            if args.ui:
                job = pool.submit(generate_flow, args.brief, model, args.timeout, args.ui, i - 1)
            else:
                job = pool.submit(generate, args.brief, model, args.timeout)
            jobs[job] = (i, model)
        for job in as_completed(jobs):
            index, model = jobs[job]
            path = args.out / f"{index:02}.json"
            try:
                result = (validate_flow if args.ui else validate)(job.result(), model)
                with path.open("x", encoding="utf-8") as file:
                    json.dump(result, file, ensure_ascii=False, indent=2)
                    file.write("\n")
                print(f"{model} → {path}", flush=True)
            except (OSError, HTTPException, ValueError, RecursionError) as error:
                failed = True
                print(f"{model} failed: {error}", file=sys.stderr)
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
