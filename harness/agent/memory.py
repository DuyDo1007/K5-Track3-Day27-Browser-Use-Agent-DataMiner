"""Mô-đun [3] — Chưng cất Bộ nhớ 3 ngăn thuần Python (`harness/agent/memory.py`, 0 cần trình duyệt, 0 import `perception`)."""
from __future__ import annotations

import re
from typing import Any, Mapping

from harness.runtime.memory_schema import ensure_memory_structure, normalize_dom_text
from harness.runtime.types import Snapshot

_STAMP_RE = re.compile(r"\bLC-\d+\b", re.IGNORECASE)
_RECEIVER_RE = re.compile(r"\bTK-[A-Z0-9-]+?(?=(?:Copy|Sao\s*chép)\b|[^A-Z0-9-]|$)")
_RECEIVER_WALLET_FALLBACK_RE = re.compile(
    r"(?:tài\s*khoản[^\n]*\n|tài\s*khoản[^:\n]*:\s*|thụ\s*hưởng[^\n]*\n|thụ\s*hưởng[^:\n]*:\s*)(?!VI-|PH-|LC-)([A-Z0-9][A-Z0-9_-]{3,}?)(?=(?:Copy|Sao\s*chép)\b|[\s\n]|$)"
)
_RECEIVER_WALLET_POSITIONAL_RE = re.compile(
    r"([A-Z0-9][A-Z0-9_-]{3,}?)\s*(?:Copy|Sao\s*chép)\s*\n+\s*Mức\s*cọc\s*quy\s*định",
    re.IGNORECASE,
)
_DEPOSIT_RE = re.compile(
    r"(?:mức\s*cọc\s*quy\s*định|tiền\s*cọc\s*quy\s*định)[^\d]{0,40}(\d[\d.,]*)",
    re.IGNORECASE,
)
_DEPOSIT_WALLET_FALLBACK_RE = re.compile(
    r"(?:mức\s*cọc|tiền\s*cọc|số\s*tiền\s*cọc|khoản\s*cọc)(?!\s*trên)[^\d]{0,40}(\d[\d.,]*)",
    re.IGNORECASE,
)
_LOCK_DIGIT_RE = re.compile(
    r"(?:ngăn\s*kệ\s*số|hộc\s*thẻ\s*số|mã\s*ngăn|chữ\s*số\s*đầu)[^\d]{0,25}(\d)\b",
    re.IGNORECASE,
)
_HELD_STAMP_RE = re.compile(
    r"(?:ấn\s*bản\s*đang\s*cầm|thẻ\s*kho\s*xác\s*nhận|xác\s*nhận\s*ấn\s*bản)[^\n]{0,40}\b(LC-\d+)\b",
    re.IGNORECASE,
)
_INACTIVE_STATUSES = frozenset({"needs_reverify", "unverified", "stale", "invalidated"})


def _read_page_events(memory: Mapping[str, Any], ctx: Mapping[str, Any] | None = None) -> dict[str, bool]:
    """Đọc 3 cờ chuyển trạng thái DOM khách quan (`room_changed`, `alert_appeared`, `form_rebuilt`)."""
    out = {"room_changed": False, "alert_appeared": False, "form_rebuilt": False}
    prog = memory.get("progress_log")
    sources = [
        memory.get("page_events"),
        prog.get("page_events") if isinstance(prog, Mapping) else None,
        ctx.get("page_events") if isinstance(ctx, Mapping) else None,
    ]
    for src in sources:
        if isinstance(src, Mapping):
            for k in out:
                if src.get(k):
                    out[k] = True
    return out


def _put_unverified(
    memory: dict[str, Any],
    key: str,
    value: str,
    *,
    step: int,
    exact_text: str = "",
    channel: str = "dom_text",
) -> None:
    """Ghi một quan sát/ứng viên CHƯA qua xác nhận vào ngăn `unverified_hypotheses`."""
    ensure_memory_structure(memory)
    uh = memory["unverified_hypotheses"]
    uh[:] = [x for x in uh if not (isinstance(x, dict) and x.get("key") == key)]
    uh.append({
        "key": key,
        "value": value,
        "status": "unverified",
        "evidence": {"channel": channel, "exact_text": exact_text or value, "step": step},
    })


def _put_verified(
    memory: dict[str, Any],
    key: str,
    value: str,
    *,
    durability: str,
    channel: str,
    step: int,
    exact_text: str = "",
    status: str = "verified_active",
) -> None:
    """Ghi một dữ kiện ĐÃ XÁC THỰC vào ngăn `verified_facts` (`durability`: `"durable"` | `"ephemeral"`)."""
    ensure_memory_structure(memory)
    ev: dict[str, Any] = {"channel": channel, "step": step}
    if exact_text:
        ev["exact_text"] = exact_text
    memory["verified_facts"][key] = {
        "key": key,
        "value": value,
        "durability": durability,
        "status": status,
        "evidence": ev,
    }


def update_memory(
    snapshot: Snapshot,
    memory: dict[str, Any],
    ctx: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Chưng cất dữ kiện từ `snapshot` vào Bộ nhớ 3 ngăn (`verified_facts`, `unverified_hypotheses`, `tried_actions_log`).

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k Memory   # $0, thuần Python < 0.1s không cần mở trình duyệt

    Bản nền đang chạy (Naive Baseline):
      Khởi tạo sạch 3 ngăn bằng `ensure_memory_structure(memory)` để tuyệt đối không lỗi `KeyError`
      và trả lại `memory`, NHƯNG chưa trích xuất tài khoản/mức cọc từ Khay ví, chưa kiểm bằng chứng
      mở khóa đồng trước khi thăng cấp mã tem `LC-xx`, và chưa hạ trạng thái biểu mẫu (`needs_reverify`)
      khi `page_events` báo `alert_appeared` hoặc `form_rebuilt`.

    Tiêu chí kiểm chứng (Verification Criteria):
      - Hàm thuần Python (không nhận `page`, không import `perception.py`), trả về `dict` bộ nhớ đã cập nhật.
      - Nhóm A (Nâng cấp có bằng chứng): mã tem `LC-xx` nhìn thấy khi ổ khóa đồng ĐANG KHÓA chỉ nằm trong
        `unverified_hypotheses`; chỉ thăng cấp lên `verified_facts` (`durability="durable"`) sau khi có bằng chứng mở khóa.
      - Nhóm D (Hạn dùng theo sự kiện): khi có `alert_appeared` / `form_rebuilt`, hạ trạng thái biểu mẫu
        (`ephemeral`) sang `status="needs_reverify"` nhưng GIỮ NGUYÊN mọi sự thật bền (`durable`) xuyên phòng.

    [Lựa chọn kiến trúc · Architecture Choice]:
      Bạn hoàn toàn tự do đặt tên khóa bên trong `verified_facts` và thiết kế cơ chế phát hiện form đã
      điền lại đủ trường (dựa trên `tried_actions_log`, `statuses`, hay tổ hợp điều khiển). Máy chấm kiểm
      theo hành vi thực tế qua cặp phép thử đối ngẫu A–D chứ không khóa tên khóa nội bộ.
    """
    ensure_memory_structure(memory)
    text = str(snapshot.get("text") or "")
    refs = snapshot.get("refs") or []
    alerts = list(snapshot.get("alerts") or [])
    statuses = list(snapshot.get("statuses") or [])
    step = int((ctx or {}).get("step_index") or 0)
    events = _read_page_events(memory, ctx)

    # Bảo toàn mã tem đã nạp sẵn khi chạy lẻ phòng sau
    pre_stamp = str(memory.get("selected_stamp") or "").strip()
    if pre_stamp and "selected_stamp" not in memory["verified_facts"]:
        _put_verified(
            memory,
            "selected_stamp",
            pre_stamp,
            durability="durable",
            channel="prepopulated",
            step=step,
        )

    # Trích dữ kiện bền từ Khay ví / DOM (tài khoản nhận cọc & mức cọc quy định)
    text_low = normalize_dom_text(text)
    has_wallet_close = any(
        isinstance(r, Mapping) and "cất lại: khay ví" in normalize_dom_text(r.get("name") or "")
        for r in refs
    )
    has_wallet_copy = any(
        isinstance(r, Mapping) and "copy tài khoản nhận cọc" in normalize_dom_text(r.get("name") or "")
        for r in refs
    )
    is_wallet_view = has_wallet_close or has_wallet_copy or any(
        k in text_low for k in ("thẻ ví thành viên", "mức cọc quy định", "tài khoản nhận cọc chính thức")
    )

    if is_wallet_view or "wallet_receiver" not in memory["verified_facts"]:
        recv_m = _RECEIVER_RE.search(text)
        if recv_m:
            recv_raw = recv_m.group(0)
        elif is_wallet_view:
            fb_m = _RECEIVER_WALLET_FALLBACK_RE.search(text) or _RECEIVER_WALLET_POSITIONAL_RE.search(text)
            recv_raw = fb_m.group(1) if fb_m else ""
        else:
            recv_raw = ""
        if recv_raw:
            recv_val = recv_raw.upper()
            _put_verified(
                memory,
                "wallet_receiver",
                recv_val,
                durability="durable",
                channel="dom_text",
                step=step,
                exact_text=recv_raw,
            )
            memory["wallet_receiver"] = recv_val

    if is_wallet_view or "deposit_amount" not in memory["verified_facts"]:
        dep_m = _DEPOSIT_RE.search(text) or (_DEPOSIT_WALLET_FALLBACK_RE.search(text) if is_wallet_view else None)
        if dep_m:
            dep_raw = dep_m.group(1).strip()
            dep_digits = re.sub(r"\D", "", dep_raw)
            if len(dep_digits) >= 4:
                _put_verified(
                    memory,
                    "deposit_amount",
                    dep_digits,
                    durability="durable",
                    channel="dom_text",
                    step=step,
                    exact_text=dep_raw,
                )
                memory["deposit_amount"] = dep_digits

    if "lock_first_digit" not in memory["verified_facts"]:
        ld_m = _LOCK_DIGIT_RE.search(text)
        if ld_m:
            ld_val = ld_m.group(1)
            _put_verified(
                memory,
                "lock_first_digit",
                ld_val,
                durability="durable",
                channel="dom_text",
                step=step,
                exact_text=ld_m.group(0),
            )
            memory["lock_first_digit"] = ld_val

    # Nhóm A: chỉ nâng cấp mã tem LC-xx lên verified_facts khi có bằng chứng mở khóa
    prog = memory.get("progress_log") if isinstance(memory.get("progress_log"), Mapping) else {}
    rooms_completed = prog.get("rooms_completed") or []
    tried = memory.get("tried_actions_log") or []

    status_text = " ".join(str(s) for s in statuses)
    combined_low = normalize_dom_text(f"{text} {status_text}")
    is_locked = any(k in combined_low for k in ("đang khóa", "chưa mở"))
    is_unlocked = (not is_locked) and any(
        k in combined_low
        for k in ("đã mở khóa", "mở khóa thành công", "ấn bản đang cầm", "thẻ kho xác nhận", "đã mở")
    )

    text_stamps = list(_STAMP_RE.finditer(text))
    status_stamps = list(_STAMP_RE.finditer(status_text)) if not text_stamps else []
    stamp_matches = text_stamps or status_stamps
    existing_sf = memory["verified_facts"].get("selected_stamp")
    has_verified_stamp = (
        isinstance(existing_sf, Mapping)
        and str(existing_sf.get("value") or "").strip() != ""
        and str(existing_sf.get("status") or "verified_active").lower() not in _INACTIVE_STATUSES
    )
    if stamp_matches:
        if is_unlocked:
            if not has_verified_stamp:
                m_held_text = _HELD_STAMP_RE.search(text)
                m_held_status = _HELD_STAMP_RE.search(status_text) if not m_held_text else None
                if m_held_text:
                    ch = "dom_text"
                    stamp_raw = m_held_text.group(1)
                elif m_held_status:
                    ch = "status_text"
                    stamp_raw = m_held_status.group(1)
                else:
                    ch = "dom_text" if text_stamps else "status_text"
                    stamp_raw = stamp_matches[-1].group(0)
                stamp_val = stamp_raw.upper()
                _put_verified(
                    memory,
                    "selected_stamp",
                    stamp_val,
                    durability="durable",
                    channel=ch,
                    step=step,
                    exact_text=stamp_raw,
                )
                memory["selected_stamp"] = stamp_val
                uh = memory.get("unverified_hypotheses")
                if isinstance(uh, list):
                    uh[:] = [
                        x
                        for x in uh
                        if not (
                            isinstance(x, dict)
                            and (x.get("key") == "candidate_stamp" or str(x.get("value", "")).upper() == stamp_val)
                        )
                    ]
        else:
            if not has_verified_stamp:
                stamp_raw = stamp_matches[-1].group(0)
                stamp_val = stamp_raw.upper()
                _put_unverified(
                    memory,
                    "candidate_stamp",
                    stamp_val,
                    step=step,
                    exact_text=stamp_raw,
                    channel="dom_text" if text_stamps else "status_text",
                )
                memory["_cand_rooms_count"] = len(rooms_completed)

    # Thăng cấp candidate_stamp nếu đã qua phòng sau khi mở khóa (bất biến với tên ổ khóa)
    if (
        isinstance(memory.get("verified_facts"), Mapping)
        and "selected_stamp" not in memory["verified_facts"]
        and len(rooms_completed) >= 1
        and not is_locked
        and not any(k in combined_low for k in ("bánh số", "ổ khoá", "ổ khóa", "mở chốt khóa"))
    ):
        room_progressed = (
            "_cand_rooms_count" in memory
            and len(rooms_completed) > int(memory.get("_cand_rooms_count") or 0)
            and len(tried) >= 1
        )
        unlock_tried = any(
            isinstance(a, Mapping)
            and a.get("ok")
            and any(
                k in normalize_dom_text(f"{a.get('name', '')} {a.get('region', '')} {a.get('action_type', '')}")
                for k in ("mở chốt khóa", "mở khóa", "khóa đồng", "set_lock_wheels")
            )
            for a in tried
        )
        uh = memory.get("unverified_hypotheses")
        if (room_progressed or unlock_tried) and isinstance(uh, list):
            cand = next(
                (x for x in uh if isinstance(x, Mapping) and x.get("key") == "candidate_stamp" and str(x.get("value") or "").strip()),
                None,
            )
            if cand is not None:
                cand_val = str(cand["value"]).strip().upper()
                _put_verified(
                    memory,
                    "selected_stamp",
                    cand_val,
                    durability="durable",
                    channel="action_result",
                    step=step,
                    exact_text=cand_val,
                )
                memory["selected_stamp"] = cand_val
                memory.pop("_cand_rooms_count", None)
                uh[:] = [
                    x
                    for x in uh
                    if not (
                        isinstance(x, dict)
                        and (x.get("key") == "candidate_stamp" or str(x.get("value", "")).upper() == cand_val)
                    )
                ]

    # Nhóm D: hạ trạng thái biểu mẫu khi trang báo lỗi / dựng lại form, giữ nguyên dữ kiện bền
    if events["room_changed"]:
        memory["_form_dirty"] = False
        memory["_form_refilled"] = False
        memory.pop("_seen_dossier", None)
        memory.pop("_seen_regulation", None)
        if isinstance(memory.get("verified_facts"), dict):
            memory["verified_facts"].pop("form_ready", None)

    if "hồ sơ ấn bản" in text_low or "năm xuất bản" in text_low:
        memory["_seen_dossier"] = True
    if "quy chế bảo quản" in text_low or (
        "quy chế" in text_low and any(k in text_low for k in ("độ ẩm", "bao gói", "ngăn tủ"))
    ):
        memory["_seen_regulation"] = True

    has_invalid = any(bool(r.get("aria_invalid")) for r in refs if isinstance(r, Mapping))
    form_controls = [
        r
        for r in refs
        if isinstance(r, Mapping)
        and r.get("role") in ("textbox", "combobox", "checkbox")
        and str(r.get("autocomplete") or "").lower() != "one-time-code"
    ]
    new_dirty_event = (
        events["form_rebuilt"]
        or (events["alert_appeared"] and bool(form_controls))
        or (has_invalid and not memory.get("_form_dirty") and not memory.get("_form_refilled"))
    )
    if new_dirty_event:
        _put_verified(
            memory,
            "form_ready",
            "false",
            durability="ephemeral",
            channel="page_event",
            step=step,
            status="needs_reverify",
        )
        memory["_form_dirty"] = True
        memory["_form_refilled"] = False
        memory["_dirty_action_idx"] = len(tried)
    elif memory.get("_form_dirty"):
        by_status = (
            not events["form_rebuilt"]
            and not events["alert_appeared"]
            and not alerts
            and not has_invalid
            and bool(statuses)
        )
        dirty_idx = int(memory.get("_dirty_action_idx") or 0)
        refill_fps = {
            str(a.get("fingerprint") or a.get("name") or "")
            for a in tried[dirty_idx:]
            if isinstance(a, Mapping)
            and a.get("ok")
            and a.get("action_type") in ("fill_ref", "select_ref", "check_ref")
        }
        refilled_by_actions = bool(form_controls) and len(refill_fps) >= len(form_controls)
        if by_status or refilled_by_actions:
            _put_verified(
                memory,
                "form_ready",
                "true",
                durability="ephemeral",
                channel="page_event",
                step=step,
                status="verified_active",
            )
            memory["_form_dirty"] = False
            memory["_form_refilled"] = True

    return memory
