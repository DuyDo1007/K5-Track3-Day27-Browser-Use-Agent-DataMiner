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
_HIST_RE = re.compile(
    r"(Lịch sử hành động gần nhất trong phòng:\n)(.*?)(\n</room_context>)",
    re.DOTALL,
)
_KEEP_ACTION_KEYS = ("step", "room", "action_type", "name", "region", "ok", "error_code")


def _compact_tag_json(text: str, tag: str) -> str:
    """Nén khối JSON (`{...}` hoặc `[...]`) bên trong `<tag>...</tag>` thành 1 dòng gọn."""
    pattern = re.compile(rf"<{tag}>\s*([\{{\[].*?[\}}\]])\s*</{tag}>", re.DOTALL)

    def _repl(match: re.Match[str]) -> str:
        try:
            obj = json.loads(match.group(1))
        except Exception:
            return match.group(0)
        if not isinstance(obj, (Mapping, list)):
            return match.group(0)
        compact = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
        return f"<{tag}>\n{compact}\n</{tag}>"

    return pattern.sub(_repl, text)


def _compact_room_history(text: str) -> str:
    """Giữ 6 dòng lịch sử gần nhất kèm các dòng kết luận/chặn an ninh quan trọng."""

    def _repl(match: re.Match[str]) -> str:
        prefix, body, suffix = match.group(1), match.group(2), match.group(3)
        lines = [ln for ln in body.splitlines() if ln.strip()]
        if len(lines) <= 6:
            return match.group(0)
        kept: list[str] = []
        tail_start = max(0, len(lines) - 6)
        for idx, ln in enumerate(lines):
            if idx >= tail_start or "⚖ KẾT LUẬN" in ln or "🛡 BỊ CỔNG" in ln:
                if ln not in kept:
                    kept.append(ln)
        return f"{prefix}" + "\n".join(kept) + suffix

    return _HIST_RE.sub(_repl, text)


def _compact_interactive_refs(text: str, done_names: set[str] | None = None) -> str:
    """Nén mỗi ref trên 1 dòng; lọc overlay và gắn `filled:true` cho trường đã điền."""

    def _repl(match: re.Match[str]) -> str:
        prefix, raw_arr, suffix = match.group(1), match.group(2), match.group(3)
        try:
            items = json.loads(raw_arr)
        except Exception:
            return match.group(0)
        if not isinstance(items, list):
            return match.group(0)

        has_dialog = any(isinstance(r, Mapping) and r.get("in_dialog") for r in items)
        has_closeup = any(
            isinstance(r, Mapping) and str(r.get("name") or "").startswith("Cất lại:")
            for r in items
        )

        if has_dialog:
            filtered = [r for r in items if isinstance(r, Mapping) and r.get("in_dialog")]
            if filtered:
                items = filtered
        elif has_closeup:
            filtered = [
                r
                for r in items
                if isinstance(r, Mapping)
                and (
                    str(r.get("name") or "").startswith("Cất lại:")
                    or not (
                        r.get("region") == "Căn phòng"
                        or "giá trưng bày" in str(r.get("region") or "").lower()
                        or (r.get("role") == "img" and "cận cảnh" not in str(r.get("region") or "").lower())
                    )
                )
            ]
            if filtered:
                items = filtered

        filled_set = done_names or set()
        compact_lines: list[str] = []
        for r in items:
            obj = (
                {**r, "filled": True}
                if isinstance(r, Mapping)
                and filled_set
                and r.get("role") in ("textbox", "combobox")
                and str(r.get("name") or "") in filled_set
                and str(r.get("autocomplete") or "").lower() != "one-time-code"
                else r
            )
            compact_lines.append(json.dumps(obj, ensure_ascii=False, separators=(",", ":")))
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
        for entry in tried[-5:]:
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
    mem = ctx.get("memory") if isinstance(ctx, Mapping) and isinstance(ctx.get("memory"), Mapping) else {}
    ctx_id = route.get("context_id") if isinstance(route, Mapping) else None
    refs = (snapshot.get("refs") or []) if isinstance(snapshot, Mapping) else []

    form_controls = [
        r
        for r in refs
        if isinstance(r, Mapping)
        and r.get("role") in ("textbox", "combobox", "checkbox")
        and str(r.get("autocomplete") or "").lower() != "one-time-code"
    ]
    done_names: set[str] = set()
    unfilled: list[str] = []
    if len(form_controls) >= 2:
        tried = mem.get("tried_actions_log") or []
        last_submit_idx = 0
        for idx, entry in enumerate(tried):
            if (
                isinstance(entry, Mapping)
                and entry.get("action_type") == "click_ref"
                and any(
                    k in str(entry.get("name") or "").lower()
                    for k in ("thanh toán", "đặt cọc", "xác thực", "đăng nhập", "xác nhận")
                )
            ):
                last_submit_idx = idx + 1
        dirty_idx = int(mem.get("_dirty_action_idx") or 0)
        start_idx = min(len(tried), max(last_submit_idx, dirty_idx))
        done_names = {
            str(a.get("name") or "")
            for a in tried[start_idx:]
            if isinstance(a, Mapping)
            and a.get("ok")
            and a.get("action_type") in ("fill_ref", "select_ref", "check_ref")
        }
        unfilled = [
            str(r.get("name") or "")
            for r in form_controls
            if (r.get("role") == "checkbox" and r.get("checked") is False)
            or (r.get("role") != "checkbox" and str(r.get("name") or "") not in done_names)
        ]

    text = _PROGRESS_RE.sub(_shrink_progress, text)
    for tag in ("delegation", "route_and_tools", "verified_facts", "unverified_hypotheses"):
        text = _compact_tag_json(text, tag)
    text = _compact_room_history(text)
    text = _compact_interactive_refs(text, done_names)

    hints: list[str] = []
    if ctx_id == "khi_ap" and not (mem.get("_seen_dossier") and mem.get("_seen_regulation")):
        hints.append(
            "Lưu ý Buồng Khí Áp: hãy mở đọc ĐỦ cả Hồ sơ ấn bản lẫn Bảng quy chế bảo quản của phiên này trước khi chọn phương án tại trạm điều khiển."
        )
    if ctx_id == "muc_luc" and any(
        isinstance(r, Mapping)
        and not str(r.get("name") or "").lower().startswith("cất lại:")
        and "bánh số" in str(r.get("name") or "").lower()
        for r in refs
    ):
        hints.append(
            'Lưu ý Ổ khóa đồng: khi đã có đủ 3 chữ số, gọi 1 lần {"type":"set_lock_wheels","code":"XYZ"} thay vì bấm lẻ từng nút Bánh số.'
        )
    if unfilled and done_names:
        hints.append(
            f"Lưu ý biểu mẫu: Các trường còn trống cần điền tiếp: {', '.join(unfilled)} (không điền lặp trường đã điền)."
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
