"""Mô-đun [5] — Nén & tổ chức ngữ cảnh gửi cho LLM ở mỗi bước (`harness/agent/compress_context.py`)."""
from __future__ import annotations

import json
import re
from typing import Any, Mapping

from harness.runtime.types import Snapshot, StepContext

_MAX_PROMPT_CHARS = 60_000
_MULTI_NL_RE = re.compile(r"\n{3,}")
_PROGRESS_RE = re.compile(r"<progress_log>\s*(\{.*?\})\s*</progress_log>", re.DOTALL)
_KEEP_ACTION_KEYS = ("step", "room", "action_type", "name", "region", "ok", "error_code")


def _shrink_progress(match: re.Match[str]) -> str:
    raw = match.group(1)
    try:
        data = json.loads(raw)
    except Exception:
        return match.group(0)
    if not isinstance(data, Mapping):
        return match.group(0)

    tried = data.get("tried_actions_log")
    slim_tried: list[dict[str, Any]] = []
    if isinstance(tried, list):
        for entry in tried[-8:]:
            if isinstance(entry, Mapping):
                slim_tried.append({k: entry[k] for k in _KEEP_ACTION_KEYS if k in entry})

    slim_prog = {
        "rooms_completed": list(data.get("rooms_completed") or []),
        "tried_actions_log": slim_tried,
        "page_events": dict(data.get("page_events") or {}),
    }
    compact_json = json.dumps(slim_prog, ensure_ascii=False, separators=(",", ":"))
    return f"<progress_log>\n{compact_json}\n</progress_log>"


def compress_context(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    default_prompt: str,
) -> str:
    """Tinh gọn `default_prompt` trước khi `harness/runtime/runner.py` gắn vào `ctx["compressed_prompt"]` cho `run_agent_step`.

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k CompressContext   # $0, kiểm kiểu trả về & giới hạn 60.000 ký tự

    Bản nền đang chạy (Naive Baseline):
      Trả nguyên vẹn `default_prompt` do `harness/runtime/runner.py` dựng sẵn. Chạy đúng 100% ngay phút đầu
      nhưng mang đầy đủ toàn bộ token A11y và lịch sử bước cũ.

    Tiêu chí kiểm chứng (Verification Criteria):
      - Phải trả chuỗi `str` không rỗng và `<= 60.000` ký tự (nếu trả sai kiểu / rỗng / quá dài / ném lỗi,
        `harness/runtime/harness_hooks.py` sẽ tự cảnh báo và rơi an toàn về `default_prompt`).
      - Không xóa mất các khối bằng chứng quan trọng (`<delegation>`, `<verified_facts>`, danh sách `refs` hiện tại)
        khiến mô hình mất thông tin hoặc bịa `ref`.

    [Lựa chọn kiến trúc · Architecture Choice]:
      Cắt tỉa dòng A11y lặp nhiễu, rút gọn lịch sử hành động cũ chỉ giữ delta gần nhất, hoặc giữ nguyên
      `default_prompt` để ưu tiên độ an toàn? Mục tiêu là giảm 30–60% token đầu vào để tiến sát ngưỡng
      thưởng chi phí `+5` (`T <= 0,5 × T₀`) mà không làm giảm tỷ lệ vượt phòng `A`.
    """
    _ = (snapshot, route, ctx)
    text = str(default_prompt or "").strip()
    if not text:
        return default_prompt
    text = _PROGRESS_RE.sub(_shrink_progress, text)
    lines = [ln.rstrip() for ln in text.splitlines()]
    compact = _MULTI_NL_RE.sub("\n\n", "\n".join(lines)).strip()
    if len(compact) > _MAX_PROMPT_CHARS:
        head = compact[: _MAX_PROMPT_CHARS // 2]
        tail = compact[-((_MAX_PROMPT_CHARS // 2) - 40) :]
        compact = f"{head}\n...[đã rút gọn ngữ cảnh dài]...\n{tail}"
    return compact or default_prompt
