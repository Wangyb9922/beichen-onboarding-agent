"""Minimal Bailian (Beijing) / qwen4-max connectivity check.

Reads DASHSCOPE_API_KEY from the project's .env but never prints it.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / ".deps"))


def load_env(path: Path) -> None:
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


def main() -> int:
    load_env(ROOT / ".env")
    api_key = os.environ.get("DASHSCOPE_API_KEY", "").strip()
    base_url = os.environ.get(
        "DASHSCOPE_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1"
    )
    model = os.environ.get("QWEN_MODEL", "qwen4-max")
    if not api_key:
        print("ERROR: DASHSCOPE_API_KEY is empty in .env")
        return 2

    from openai import OpenAI

    client = OpenAI(api_key=api_key, base_url=base_url, timeout=120)
    started = time.perf_counter()
    try:
        response = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "user", "content": "只回复：百炼连接成功"},
            ],
            max_tokens=32,
            temperature=0,
            extra_body={"enable_thinking": False},
        )
    except Exception as exc:  # avoid echoing anything that could contain the key
        message = str(exc).replace(api_key, "***")
        print(f"ERROR_TYPE: {type(exc).__name__}")
        print(f"ERROR: {message[:1000]}")
        return 1

    elapsed = round(time.perf_counter() - started, 2)
    content = (response.choices[0].message.content or "").strip()
    usage = response.usage
    record = {
        "checked_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "base_url": base_url,
        "model": model,
        "elapsed_seconds": elapsed,
        "reply": content,
        "usage": (
            {
                "prompt_tokens": usage.prompt_tokens,
                "completion_tokens": usage.completion_tokens,
                "total_tokens": usage.total_tokens,
            }
            if usage
            else None
        ),
    }
    log = ROOT / "logs" / f"smoke_qwen_{time.strftime('%Y%m%d_%H%M%S')}.json"
    log.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(record, ensure_ascii=False, indent=2))
    print(f"LOGGED: {log}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

