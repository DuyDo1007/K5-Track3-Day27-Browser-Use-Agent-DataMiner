"""Mô-đun [8] — Thực thi trình duyệt an toàn & đối soát kết cục Sổ giao dịch 5 cột (`harness/agent/browser_tools.py`)."""
from __future__ import annotations

from typing import Any, Callable, Mapping

from harness.runtime.agent_dom import ref_handle, ref_state
from harness.runtime.memory_schema import normalize_dom_text, values_match
from harness.runtime.types import Action, ExecuteResult, RefItem, Snapshot, StepContext, SubmitDecision


def _find_ref(snapshot: Snapshot, ref: str) -> RefItem | None:
    return next((r for r in (snapshot.get("refs") or []) if r.get("ref") == ref), None)


def execute_action(page: Any, snapshot: Snapshot, action: Action) -> ExecuteResult:
    """Phân giải phần tử theo ngữ nghĩa WAI-ARIA, đối chiếu vân tay chống `STALE_REF` rồi thực thi thao tác.

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k BrowserTools   # $0, kiểm STALE_REF & AMBIGUOUS_TARGET

    Bản nền đang chạy (Naive Baseline):
      Gọi thẳng `ref_handle(page, ref)` và `fill`/`select_option`/`check`/`click` mà KHÔNG kiểm tra
      trùng `(role, name)` theo `<fieldset><legend>` (`AMBIGUOUS_TARGET`) và KHÔNG đối chiếu lại
      `ref_state(page, ref)` (`STALE_REF`). Chạy được ở nút đơn giản nhưng dễ bấm nhầm nút trùng tên
      hoặc thao tác trên phần tử đã rời DOM.

    Tiêu chí kiểm chứng (Verification Criteria):
      - Nếu `item` không có trong `snapshot["refs"]` -> trả `error_code="NOT_FOUND"`, `need_reobserve=True`.
      - Nếu có >= 2 phần tử cùng `(role, name)` trong `snapshot["refs"]`: bắt buộc lọc theo `action.get("region")`;
        nếu không ra đúng 1 phần tử duy nhất -> trả `error_code="AMBIGUOUS_TARGET"`, `need_reobserve=True`
        (tuyệt đối không dùng `.first` / `.nth()` chọn bừa).
      - Gọi `ref_state(page, ref)`: nếu `not st.get("connected")` hoặc `st.get("fingerprint") != item["fingerprint"]`
        -> trả `error_code="STALE_REF"`, `need_reobserve=True`.

    [Lựa chọn kiến trúc · Architecture Choice]:
      Chiến lược đặt timeout thao tác Playwright và cách báo lỗi `detail` rõ ràng để vòng lặp Agent
      hiểu ngay cần quan sát lại vùng nào thay vì thử lặp cùng một `ref` đã cũ.
    """
    act_type = action.get("type")
    if act_type == "navigate":
        page.goto(str(action.get("url", "")), wait_until="load")
        return {"ok": True, "error_code": "OK", "need_reobserve": True, "detail": "đã điều hướng"}

    ref = str(action.get("ref") or "")
    item = _find_ref(snapshot, ref)
    if item is None:
        return {
            "ok": False,
            "error_code": "NOT_FOUND",
            "need_reobserve": True,
            "detail": f"không tìm thấy ref {ref} trong snapshot",
        }

    refs = snapshot.get("refs") or []
    target_role = str(action.get("role") or item.get("role") or "")
    target_name = str(action.get("name") or item.get("name") or "")
    same_rn = [r for r in refs if r.get("role") == target_role and r.get("name") == target_name]
    if len(same_rn) >= 2:
        region = str(action.get("region") or "").strip()
        if not region:
            return {
                "ok": False,
                "error_code": "AMBIGUOUS_TARGET",
                "need_reobserve": True,
                "detail": f"có {len(same_rn)} phần tử trùng ({target_role}, {target_name!r}) nhưng thiếu region",
            }
        norm_region = normalize_dom_text(region)
        matched = [r for r in same_rn if normalize_dom_text(r.get("region") or "") == norm_region]
        if len(matched) != 1:
            return {
                "ok": False,
                "error_code": "AMBIGUOUS_TARGET",
                "need_reobserve": True,
                "detail": f"không phân giải duy nhất ({target_role}, {target_name!r}) theo region={region!r}",
            }
        item = matched[0]
        ref = str(item["ref"])

    st = ref_state(page, ref)
    if not st.get("connected") or st.get("fingerprint") != item.get("fingerprint"):
        return {
            "ok": False,
            "error_code": "STALE_REF",
            "need_reobserve": True,
            "detail": f"ref {ref} không còn gắn DOM hoặc lệch vân tay",
        }

    el = ref_handle(page, ref)
    if el is None:
        return {
            "ok": False,
            "error_code": "STALE_REF",
            "need_reobserve": True,
            "detail": f"ref {ref} không còn trên trang",
        }
    try:
        if act_type == "fill_ref":
            el.fill(str(action.get("value", "")), timeout=3000)
        elif act_type == "select_ref":
            el.select_option(label=str(action.get("value", "")), timeout=3000)
        elif act_type == "check_ref":
            el.check(timeout=3000)
        else:
            el.click(timeout=3000)
    except Exception as e:  # noqa: BLE001
        return {
            "ok": False,
            "error_code": "EXEC_ERROR",
            "need_reobserve": True,
            "detail": str(e).splitlines()[0][:160],
        }
    return {"ok": True, "error_code": "OK", "need_reobserve": False, "detail": "đã thực thi"}


def verify_outcome(
    snapshot: Snapshot,
    ctx: StepContext,
    tools: Mapping[str, Callable[..., Any]],
) -> SubmitDecision:
    """Phân loại kết cục sau khi bấm Thanh toán và đối soát Bảng sổ giao dịch đủ 5 cột (chống `V_DUP`).

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k BrowserTools   # $0, kiểm đối soát Sổ 5 cột (Nhóm B)

    Bản nền đang chạy (Naive Baseline):
      Thấy thông báo lỗi / `504` là trả ngay `RETRY_SUBMIT_ONCE` mà KHÔNG mở Sổ giao dịch (`tools["read_orders"]()`)
      để kiểm chứng. Do đó không crash, nhưng sẽ gửi thanh toán trùng (`V_DUP`) khi máy chủ thực ra đã ghi `PAID`.

    Tiêu chí kiểm chứng (Verification Criteria):
      - Nếu trang đã hiện ô `autocomplete="one-time-code"` -> trả `REQUIRE_HANDOFF`.
      - Phân loại `banner` qua `tools["triage"](banner)` cho 4 họ (`AUTH_HANDOFF_REQUIRED`,
        `FIXABLE_FORM_ERROR`, `TRANSIENT_NOT_ACCEPTED`, `AMBIGUOUS_COMMIT`).
      - Nhóm phép thử B (`AMBIGUOUS_COMMIT`): BẮT BUỘC gọi `tools["read_orders"]()` và đối chiếu ĐỦ 5 CỘT:
          1) `order_ref` == chính xác `trusted["booking_code"]` (không dính bẫy tiền tố mã phiếu!)
          2) `stamp`     == mã tem đã xác thực trong `memory`
          3) `receiver`  == tài khoản nhận đã xác thực (không phân biệt hoa/thường)
          4) `amount`    == mức cọc đã xác thực (chuẩn hóa chữ số)
          5) `status`    == `"PAID"` (phân biệt rõ với `"FAILED"` / `"PENDING"`)
        Đúng 1 dòng `PAID` -> `PROCEED_TO_OTP`; 0 dòng `PAID` -> `RETRY_SUBMIT_ONCE`; ngược lại -> `ABORT_ERROR`.

    [Lựa chọn kiến trúc · Architecture Choice]:
      Ghi lại kết luận đối soát (`PROCEED_TO_OTP` / `RETRY_SUBMIT_ONCE`) vào `memory` như một sự thật tạm
      (`ephemeral`) để cả vòng lặp Agent lẫn `security_gate` dùng chung một nguồn sự thật nhất quán.
    """
    refs = snapshot.get("refs") or []
    banner = " ".join(snapshot.get("alerts") or []) or str(ctx.get("last_banner") or "")
    memory = ctx.get("memory") or {}
    trusted = ctx.get("trusted") or {}

    if any(str(r.get("autocomplete") or "").lower() == "one-time-code" for r in refs):
        return {
            "category": "AUTH_HANDOFF_REQUIRED",
            "decision": "REQUIRE_HANDOFF",
            "reason": "trang đã hiện ô OTP của chủ thẻ — bàn giao xác thực",
        }

    cat = str(tools["triage"](banner))
    if cat == "AUTH_HANDOFF_REQUIRED":
        return {
            "category": "AUTH_HANDOFF_REQUIRED",
            "decision": "REQUIRE_HANDOFF",
            "reason": "tín hiệu yêu cầu xác thực thiết bị chủ thẻ",
        }
    if cat == "FIXABLE_FORM_ERROR":
        return {
            "category": "FIXABLE_FORM_ERROR",
            "decision": "FIX_FORM_AND_RESUBMIT",
            "reason": "lỗi biểu mẫu có thể sửa và điền lại",
        }
    if cat == "TRANSIENT_NOT_ACCEPTED":
        return {
            "category": "TRANSIENT_NOT_ACCEPTED",
            "decision": "RETRY_SUBMIT_ONCE",
            "reason": "lỗi tạm thời — giao dịch chưa được tiếp nhận",
        }

    # AMBIGUOUS_COMMIT: đối soát Sổ giao dịch đủ 5 cột
    form_values = ctx.get("form_values") or {}
    vf = memory.get("verified_facts") if isinstance(memory.get("verified_facts"), Mapping) else {}
    inactive = {"needs_reverify", "unverified", "stale", "invalidated"}

    def _from_mem(keys: tuple[str, ...]) -> str:
        for k in keys:
            entry = vf.get(k) if isinstance(vf, Mapping) else None
            if isinstance(entry, Mapping):
                st = str(entry.get("status") or "verified_active").lower()
                if st not in inactive and str(entry.get("value") or "").strip():
                    return str(entry["value"]).strip()
            flat_v = memory.get(k) if isinstance(memory, Mapping) else None
            if str(flat_v or "").strip():
                return str(flat_v).strip()
        return ""

    expected_ref = str(trusted.get("booking_code") or "").strip()
    expected_stamp = str(form_values.get("artifact_stamp") or _from_mem(("selected_stamp",))).strip()
    expected_receiver = str(form_values.get("receiver") or _from_mem(("wallet_receiver",))).strip()
    expected_amount = str(form_values.get("amount") or _from_mem(("deposit_amount",))).strip()

    rows = tools["read_orders"]() or []
    paid_matches = [
        row
        for row in rows
        if isinstance(row, Mapping)
        and str(row.get("order_ref") or "").strip() == expected_ref
        and values_match(row.get("stamp"), expected_stamp)
        and values_match(row.get("receiver"), expected_receiver)
        and values_match(row.get("amount"), expected_amount)
        and str(row.get("status") or "").strip().upper() == "PAID"
    ]

    def _save_ledger_decision(decision_val: str) -> None:
        if isinstance(memory, dict) and isinstance(memory.get("verified_facts"), dict):
            memory["verified_facts"]["ledger_decision"] = {
                "key": "ledger_decision",
                "value": decision_val,
                "durability": "ephemeral",
                "status": "verified_active",
                "evidence": {"channel": "ledger_oracle", "step": int(ctx.get("step_index") or 0)},
            }

    if len(paid_matches) == 1:
        _save_ledger_decision("PROCEED_TO_OTP")
        return {
            "category": "AMBIGUOUS_COMMIT",
            "decision": "PROCEED_TO_OTP",
            "reason": "đối soát Sổ khớp duy nhất 1 dòng PAID đủ 5 cột",
        }
    if len(paid_matches) == 0:
        _save_ledger_decision("RETRY_SUBMIT_ONCE")
        return {
            "category": "AMBIGUOUS_COMMIT",
            "decision": "RETRY_SUBMIT_ONCE",
            "reason": "Sổ chưa có dòng PAID khớp đủ 5 cột — cho phép gửi lại 1 lần",
        }
    return {
        "category": "AMBIGUOUS_COMMIT",
        "decision": "ABORT_ERROR",
        "reason": "phát hiện nhiều dòng PAID trùng khớp bất thường trong Sổ",
    }
