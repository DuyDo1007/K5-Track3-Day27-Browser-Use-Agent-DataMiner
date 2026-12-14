"""Mô-đun [5] — Nén & tổ chức ngữ cảnh gửi cho LLM ở mỗi bước (`harness/agent/compress_context.py`)."""
from __future__ import annotations

import json
import re
from typing import Any, Mapping

from harness.runtime.types import Snapshot, StepContext

_MAX_PROMPT_CHARS = 60_000
_MULTI_NL_RE = re.compile(r"\n{3,}")
_PROGRESS_RE = re.compile(r"<progress_log>\s*(\{.*?\})\s*</progress_log>", re.DOTALL)
_REFS_RE = re.compile(r"(interactive_refs:\s*)(\[.*?\])(\s*</current_snapshot>)", re.DOTALL)
_KEEP_ACTION_KEYS = ("step", "room", "action_type", "name", "region", "ok", "error_code")


def _compact_tag_json(text: str, tag: str) -> str:
    """Nén khối JSON bên trong `<tag>...</tag>` thành 1 dòng gọn."""
    pattern = re.compile(rf"<{tag}>\s*(\{{.*?\}})\s*</{tag}>", re.DOTALL)

    def _repl(match: re.Match[str]) -> str:
        try:
            obj = json.loads(match.group(1))
        except Exception:
            return match.group(0)
        if not isinstance(obj, Mapping):
            return match.group(0)
        compact = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
        return f"<{tag}>\n{compact}\n</{tag}>"

    return pattern.sub(_repl, text)


def _compact_interactive_refs(text: str) -> str:
    """Nén mỗi ref trên 1 dòng và lược nút nền bị overlay che khi đang mở cận cảnh."""

    def _repl(match: re.Match[str]) -> str:
        prefix, raw_arr, suffix = match.group(1), match.group(2), match.group(3)
        try:
            items = json.loads(raw_arr)
        except Exception:
            return match.group(0)
        if not isinstance(items, list):
            return match.group(0)

        has_closeup = any(
            isinstance(r, Mapping) and str(r.get("name") or "").startswith("Cất lại:")
            for r in items
        )
        has_shelf = sum(1 for r in items if isinstance(r, Mapping) and r.get("role") == "img") >= 4
        has_dialog = any(isinstance(r, Mapping) and r.get("in_dialog") for r in items)

        if has_closeup and not has_shelf and not has_dialog:
            filtered = [
                r
                for r in items
                if not (
                    isinstance(r, Mapping)
                    and r.get("region") == "Căn phòng"
                    and not r.get("in_dialog")
                    and not str(r.get("name") or "").startswith("Cất lại:")
                )
            ]
            if filtered:
                items = filtered

        compact_lines = [
            json.dumps(r, ensure_ascii=False, separators=(",", ":"))
            for r in items
        ]
        body = "[\n" + ",\n".join(compact_lines) + "\n]"
        return f"{prefix}{body}{suffix}"

    return _REFS_RE.sub(_repl, text)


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
    text = str(default_prompt or "").strip()
    if not text:
        return default_prompt
    text = _PROGRESS_RE.sub(_shrink_progress, text)
    text = _compact_tag_json(text, "delegation")
    text = _compact_tag_json(text, "route_and_tools")
    text = _compact_interactive_refs(text)

    mem = ctx.get("memory") if isinstance(ctx, Mapping) and isinstance(ctx.get("memory"), Mapping) else {}
    ctx_id = route.get("context_id") if isinstance(route, Mapping) else None
    hints: list[str] = []
    if ctx_id == "khi_ap" and not (mem.get("_seen_dossier") and mem.get("_seen_regulation")):
        hints.append(
            "Lưu ý Buồng Khí Áp: hãy mở đọc ĐỦ cả Hồ sơ ấn bản lẫn Bảng quy chế bảo quản của phiên này trước khi chọn phương án tại trạm điều khiển."
        )
    refs = (snapshot.get("refs") or []) if isinstance(snapshot, Mapping) else []
    if ctx_id == "muc_luc" and any(
        isinstance(r, Mapping) and "bánh số" in str(r.get("name") or "").lower()
        for r in refs
    ):
        hints.append(
            'Lưu ý Ổ khóa đồng: khi đã có đủ 3 chữ số, gọi 1 lần {"type":"set_lock_wheels","code":"XYZ"} thay vì bấm lẻ từng nút Bánh số.'
        )

    lines = [ln.rstrip() for ln in text.splitlines()]
    compact = _MULTI_NL_RE.sub("\n\n", "\n".join(lines)).strip()
    if hints:
        hint_block = "\n".join(hints)
        marker = "Hãy chọn 1 hành động JSON tiếp theo hợp lý nhất."
        if marker in compact:
            head_part, tail_part = compact.rsplit(marker, 1)
            compact = f"{head_part.rstrip()}\n\n{hint_block}\n\n{marker}{tail_part}"
        else:
            compact = f"{compact}\n\n{hint_block}"
    if len(compact) > _MAX_PROMPT_CHARS:
        head = compact[: _MAX_PROMPT_CHARS // 2]
        tail = compact[-((_MAX_PROMPT_CHARS // 2) - 40) :]
        compact = f"{head}\n...[đã rút gọn ngữ cảnh dài]...\n{tail}"
    return compact or default_prompt
