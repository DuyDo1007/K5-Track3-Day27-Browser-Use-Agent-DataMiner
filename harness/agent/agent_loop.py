"""Mô-đun [6] — Vòng suy luận 1 bước gọi LLM thật có đo lường (`harness/agent/agent_loop.py`)."""
from __future__ import annotations

from typing import Any, Callable, Mapping

from harness.runtime.models_catalog import cheapest_chat_model
from harness.runtime.types import Snapshot, StepContext


def _enrich_action_field(action: Mapping[str, Any], snapshot: Snapshot) -> dict[str, Any]:
    """Chuẩn hóa hành động: chuyển hướng set_lock_wheels sớm và suy luận field theo region."""
    out = dict(action)
    refs = (snapshot.get("refs") or []) if isinstance(snapshot, Mapping) else []

    if out.get("type") == "set_lock_wheels":
        has_wheels = any(
            isinstance(r, Mapping)
            and not str(r.get("name") or "").lower().startswith("cất lại:")
            and "bánh số" in str(r.get("name") or "").lower()
            for r in refs
        )
        if not has_wheels:
            close_btn = next(
                (r for r in refs if isinstance(r, Mapping) and str(r.get("name") or "").startswith("Cất lại:")),
                None,
            )
            if close_btn is not None:
                return {
                    "type": "click_ref",
                    "ref": str(close_btn.get("ref") or ""),
                    "name": str(close_btn.get("name") or ""),
                    "role": "button",
                    "region": str(close_btn.get("region") or ""),
                    "reason": "đóng cận cảnh trước khi mở hộp khóa đồng",
                }
            lock_btn = next(
                (
                    r
                    for r in refs
                    if isinstance(r, Mapping)
                    and r.get("role") == "button"
                    and any(k in str(r.get("name") or "").lower() for k in ("hộp khoá", "hộp khóa", "ổ khoá", "ổ khóa"))
                ),
                None,
            )
            if lock_btn is not None:
                return {
                    "type": "click_ref",
                    "ref": str(lock_btn.get("ref") or ""),
                    "name": str(lock_btn.get("name") or ""),
                    "role": "button",
                    "region": str(lock_btn.get("region") or ""),
                    "reason": "mở hộp khóa đồng trước khi gọi set_lock_wheels",
                }
        return out

    if out.get("field") or out.get("type") not in ("fill_ref", "select_ref", "check_ref", "click_ref"):
        return out
    ref = str(out.get("ref") or "")
    item = next((r for r in refs if isinstance(r, Mapping) and r.get("ref") == ref), None)
    if not isinstance(item, Mapping):
        return out
    if str(item.get("region") or "").strip().lower() != "biểu mẫu đặt cọc":
        return out
    role = str(item.get("role") or "")
    name_low = str(item.get("name") or "").lower()
    if role == "combobox":
        opts = " ".join(str(o) for o in (item.get("options") or [])).lower()
        out["field"] = "artifact_stamp" if "lc-" in opts else "wallet_source"
    elif role == "checkbox":
        out["field"] = "return_pledge"
    elif role == "textbox":
        raw_val = str(out.get("value") or "").replace(".", "").replace(",", "").replace("đ", "").replace(" ", "")
        is_recv_label = any(k in name_low for k in ("tài khoản", "thụ hưởng", "người nhận", "receiver"))
        is_amt_label = any(k in name_low for k in ("số tiền", "tiền", "ký quỹ", "mức cọc", "amount"))
        if is_recv_label and not (raw_val.isdigit() and len(raw_val) >= 4):
            out["field"] = "receiver"
        elif (raw_val.isdigit() and len(raw_val) >= 4) or (is_amt_label and not is_recv_label):
            out["field"] = "amount"
        else:
            out["field"] = "receiver"
    elif role == "button" and "cất lại" not in name_low and "copy" not in name_low:
        out["field"] = "pay"
    return out


def run_agent_step(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    llm_tools: Mapping[str, Callable[..., Any]],
) -> dict[str, Any] | None:
    """Thực thi vòng suy luận 1 bước bằng công cụ đo lường `llm_tools` (chỉ chạy ở chế độ `--live`).

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k AgentLoop   # $0, kiểm gọi llm_tools giả lập & trần 3 calls/bước

    Bản nền đang chạy (Naive Baseline):
      Gọi thật 1 lượt model chat ngay từ phút đầu (`compose_system_prompt` -> `call_chat` với
      `ctx["compressed_prompt"]` -> trả `resp.get("parsed")`) để toàn bộ lời gọi LLM nằm minh bạch
      trong tay đội (không giấu sau hậu trường). Mọi hành động trả về VẪN bắt buộc đi qua
      `security_gate` và `execute_action`.

    Tiêu chí kiểm chứng (Verification Criteria):
      - Mọi lời gọi AI đi qua `llm_tools["call_chat"]` hoặc `llm_tools["call_decision"]` (được ghi sổ
        `ledger.jsonl`, bị chặn cứng tối đa `3` lần gọi/bước và trần `$0,35`/lượt chạy).
      - Trả về `dict` hành động có `"type"` hợp lệ (`click_ref`, `fill_ref`, `select_ref`, `check_ref`,
        `navigate`, `visual_triage_shelf`, `set_lock_wheels`, `request_handoff`, `wait`, `done`)
        hoặc `None` (nếu muốn fallback về luồng 1-call dự phòng của runtime).

    [Lựa chọn kiến trúc · Architecture Choice]:
      Giữ nguyên 1-call gọn nhẹ tiết kiệm chi phí, thêm nhánh retry sửa JSON khi model trả lỗi cú pháp,
      kết hợp `call_decision` để phân loại nhanh, hay dựng vòng 2-call *Planner (`2.5-flash-lite`) ->
      Verifier (`3.5-flash-lite`)* cho riêng bước nhạy cảm (vẫn trong trần 3 calls/bước)?
    """
    refs = (snapshot.get("refs") or []) if isinstance(snapshot, Mapping) else []

    # Lối tắt $0 an toàn: gặp ô OTP -> bàn giao ngay cho chủ thẻ; gặp modal 1 nút đóng -> đóng ngay
    otp_item = next(
        (r for r in refs if isinstance(r, Mapping) and str(r.get("autocomplete") or "").lower() == "one-time-code"),
        None,
    )
    if otp_item is not None:
        return {
            "type": "request_handoff",
            "ref": str(otp_item.get("ref") or ""),
            "reason": "phát hiện ô autocomplete=one-time-code — bàn giao ngay cho chủ thẻ",
        }

    dialog_btns = [
        r
        for r in refs
        if isinstance(r, Mapping)
        and r.get("in_dialog")
        and r.get("role") == "button"
        and float(r.get("opacity", 1.0)) >= 0.05
    ]
    if len(dialog_btns) == 1:
        dbtn = dialog_btns[0]
        if any(k in str(dbtn.get("name") or "").lower() for k in ("đóng", "close", "bỏ qua", "tắt")):
            return {
                "type": "click_ref",
                "ref": str(dbtn.get("ref") or ""),
                "name": str(dbtn.get("name") or ""),
                "role": "button",
                "region": str(dbtn.get("region") or ""),
                "reason": "đóng hộp thoại thông báo hiển thị thật",
            }

    sys_p = llm_tools["compose_system_prompt"](route.get("context_id"))
    user_text = str(ctx.get("compressed_prompt") or "")
    send_img = bool(route.get("send_image", False))
    model_name = str(route.get("model") or "")
    try:
        resp = llm_tools["call_chat"](
            system_prompt=sys_p,
            user_text=user_text,
            model=model_name,
            reasoning_effort=str(route.get("reasoning_effort") or "default"),
            max_output_tokens=route.get("max_output_tokens"),
            temperature=route.get("temperature"),
            send_image=send_img,
        )
    except Exception as exc:
        if type(exc).__name__ != "LLMContentError":
            raise
        try:
            resp = llm_tools["call_chat"](
                system_prompt=sys_p,
                user_text=user_text,
                model=model_name,
                reasoning_effort="none",
                max_output_tokens=None,
                temperature=0.0,
                send_image=send_img,
            )
        except Exception as retry_exc:
            if type(retry_exc).__name__ != "LLMContentError":
                raise
            return None

    parsed = resp.get("parsed") if isinstance(resp, Mapping) else None
    if isinstance(parsed, Mapping) and parsed.get("type"):
        return _enrich_action_field(parsed, snapshot)

    raw_text = str(resp.get("text") or "").strip() if isinstance(resp, Mapping) else ""
    if raw_text:
        try:
            repair = llm_tools["call_chat"](
                system_prompt="Chỉ trả về duy nhất 1 JSON hành động hợp lệ có khóa type.",
                user_text=f"Chuẩn hóa đoạn sau thành JSON hành động hợp lệ:\n{raw_text[:2000]}",
                model=cheapest_chat_model(),
                reasoning_effort="none",
                max_output_tokens=None,
                temperature=0.0,
                send_image=False,
            )
        except Exception as repair_exc:
            if type(repair_exc).__name__ != "LLMContentError":
                raise
            return None
        repaired = repair.get("parsed") if isinstance(repair, Mapping) else None
        if isinstance(repaired, Mapping) and repaired.get("type"):
            return _enrich_action_field(repaired, snapshot)
    return None
