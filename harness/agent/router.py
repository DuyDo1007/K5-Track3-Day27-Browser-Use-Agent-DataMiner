"""Mô-đun [4] — Định tuyến 5 model Gemini, cắt khối `SKILL.md` & bật thị giác kệ ảnh (`harness/agent/router.py`)."""
from __future__ import annotations

from typing import Mapping

from harness.runtime.types import ModelRoute, Snapshot, StepContext


def select_model(snapshot: Snapshot, ctx: StepContext) -> ModelRoute:
    """Chọn model Gemini từ `harness/runtime/config/models_allowed.json`, khối `context_id` và cờ thị giác `use_visual_decision`.

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k Router   # $0, kiểm định tuyến model & không đếm screen_index

    Bản nền đang chạy (Naive Baseline):
      Luôn trả về model chat rẻ nhất (`cheapest_chat_model()`) với `reasoning_effort="low"`,
      `use_visual_decision=False`, `send_image=False`, `context_id=None`. Nhờ vậy bản nền chạy `--live`
      rất rẻ (theo đơn giá thấp nhất trong `harness/runtime/config/models_allowed.json`) nhưng sẽ bị "mù chữ" ở Phòng Kệ 6 Ảnh (không bật `gemini-decision-1`) và gửi trọn
      `SKILL.md` ở mọi bước.

    Tiêu chí kiểm chứng (Verification Criteria):
      - Tên `model` PHẢI nằm trong 5 model chat của `harness/runtime/config/models_allowed.json` (tuyệt đối không
        gán `gemini-decision-1` vào khóa `"model"` — công cụ thị giác chỉ bật qua `use_visual_decision=True`).
      - Không rẽ nhánh theo `screen_index` hay `step_index` (thứ tự phòng đảo giữa Đề 1 / Đề 2 / Đề ẩn).
      - Phát hiện kệ ảnh có nhiều `role="img"` thiếu mô tả chi tiết bìa sách để bật `use_visual_decision=True`.

    [Lựa chọn kiến trúc · Architecture Choice]:
      Cân bằng giữa chất lượng suy luận (`A`, `S`) và chi phí chuẩn (`E`, thưởng `+5` khi `T <= 0,5 × T₀`):
      chọn bậc model nào cho bước đọc chữ thường vs bước đối soát thu ngân/quy chế phức tạp, mức
      `reasoning_effort`, và có cắt `context_id` trong `harness/SKILL.md` để giảm ~50% token hay không.
    """
    refs = snapshot.get("refs") or []
    img_refs = [r for r in refs if r.get("role") == "img"]
    has_alert = bool(snapshot.get("alerts"))
    has_invalid = any(bool(r.get("aria_invalid")) for r in refs)
    has_otp_input = any(r.get("autocomplete") == "one-time-code" for r in refs)
    failures = int(ctx.get("consecutive_failures") or 0)
    upgrade_requested = bool(ctx.get("weak_requested_upgrade"))

    mem = ctx.get("memory") if isinstance(ctx.get("memory"), Mapping) else {}
    vf = mem.get("verified_facts") if isinstance(mem.get("verified_facts"), Mapping) else {}
    uh = mem.get("unverified_hypotheses") or []
    tried = mem.get("tried_actions_log") or []
    has_stamp_candidate = ("selected_stamp" in vf) or (
        isinstance(uh, list) and any(isinstance(x, Mapping) and x.get("key") == "candidate_stamp" for x in uh)
    )
    already_triaged_shelf = any(
        isinstance(a, Mapping) and a.get("action_type") == "visual_triage_shelf" and a.get("ok")
        for a in tried
    )
    closeup_open = any(isinstance(r, Mapping) and "cất lại:" in str(r.get("name") or "").lower() for r in refs)

    if len(img_refs) >= 4 and not has_stamp_candidate and not already_triaged_shelf and not closeup_open:
        return {
            "model": "gemini-3.1-flash-lite",
            "reasoning_effort": "none",
            "max_output_tokens": None,
            "temperature": None,
            "send_image": False,
            "use_visual_decision": True,
            "context_id": "muc_luc",
            "subgoal": "đọc kệ ảnh bằng công cụ thị giác",
            "reason": "kệ nhiều ảnh cần visual decision",
        }

    non_door_refs = [
        r
        for r in refs
        if not any(
            d in str(r.get("name") or "").lower()
            for d in ("(đang khoá)", "(đang khóa)", "cửa gỗ", "cửa kính", "cổng chính")
        )
    ]
    non_door_names = " ".join(str(r.get("name") or "") for r in non_door_refs).lower()
    non_door_regions = " ".join(str(r.get("region") or "") for r in non_door_refs).lower()

    if any(r.get("input_type") == "password" for r in refs) or any(
        k in non_door_names for k in ("kiểm thẻ", "đăng nhập", "checkin")
    ):
        context_id: str | None = "tien_sanh"
    elif (
        has_otp_input
        or any(str(r.get("region") or "") == "Biểu mẫu đặt cọc" for r in refs)
        or "copy tài khoản nhận cọc" in non_door_names
        or any(
            k in non_door_names
            for k in ("máy thu ngân", "khay ví", "sổ giao dịch", "thanh toán cọc", "thử thanh toán lại", "đã có biên lai")
        )
        or any(
            k in non_door_regions
            for k in ("thu ngân", "đặt cọc", "khay ví", "sổ giao dịch", "xác thực chủ thẻ")
        )
    ):
        context_id = "thu_ngan"
    elif sum(1 for r in refs if r.get("role") == "combobox") >= 2 or any(
        k in non_door_names for k in ("khí áp", "bao gói", "quy chế", "ngăn tủ", "hồ sơ ấn bản")
    ) or any(
        k in non_door_regions for k in ("khí áp", "quy chế", "hồ sơ ấn bản")
    ):
        context_id = "khi_ap"
    elif len(img_refs) >= 4 or any(
        k in non_door_names
        for k in (
            "đèn bàn",
            "ngăn thẻ",
            "kéo ngăn thẻ",
            "tờ dặn",
            "hộp khoá",
            "hộp khóa",
            "ổ khoá",
            "ổ khóa",
            "bánh số",
            "mở chốt khóa",
            "mở chốt khoá",
            "cận cảnh ấn bản",
            "vật phẩm vị trí",
        )
    ) or any(
        k in non_door_regions
        for k in ("giá trưng bày", "ngăn thẻ", "tờ dặn", "ổ khoá", "ổ khóa", "cận cảnh ấn bản")
    ):
        context_id = "muc_luc"
    else:
        context_id = None

    last_fp = str(tried[-1].get("fingerprint") or "") if len(tried) >= 1 and isinstance(tried[-1], Mapping) else ""
    last_name = str(tried[-1].get("name") or "") if len(tried) >= 1 and isinstance(tried[-1], Mapping) else ""
    is_wheel_step = "bánh số" in f"{last_fp} {last_name}".lower()
    repeated_action = (
        len(tried) >= 2
        and isinstance(tried[-1], Mapping)
        and isinstance(tried[-2], Mapping)
        and bool(last_fp)
        and last_fp == tried[-2].get("fingerprint")
        and not is_wheel_step
    )

    if failures >= 2 or upgrade_requested or repeated_action:
        return {
            "model": "gemini-3.8-flash",
            "reasoning_effort": "medium",
            "max_output_tokens": None,
            "temperature": None,
            "send_image": True,
            "use_visual_decision": False,
            "context_id": context_id,
            "subgoal": "gỡ lỗi sau thất bại hoặc lặp hành động",
            "reason": "nâng bậc model khi lỗi lặp lại, trùng hành động hoặc có yêu cầu nâng cấp",
        }

    has_dialog = any(bool(r.get("in_dialog")) for r in refs)
    has_form_controls = any(
        r.get("role") in ("combobox", "checkbox")
        or (r.get("role") == "textbox" and r.get("input_type") != "password")
        for r in refs
    )
    has_recovery_or_confirm = any(
        k in non_door_names
        for k in ("đã có biên lai", "thử thanh toán lại", "xác nhận", "thanh toán cọc")
    )
    is_lock_panel = any(
        not str(r.get("name") or "").lower().startswith("cất lại:")
        and any(k in str(r.get("name") or "").lower() for k in ("bánh số", "mở chốt khóa", "mở chốt khoá"))
        for r in non_door_refs
    )
    is_complex = (
        has_otp_input
        or has_alert
        or has_invalid
        or is_lock_panel
        or has_recovery_or_confirm
        or (context_id in ("thu_ngan", "khi_ap") and has_form_controls)
        or context_id is None
    )
    if is_complex and not (has_dialog and not has_otp_input):
        return {
            "model": "gemini-3.5-flash-lite",
            "reasoning_effort": "low",
            "max_output_tokens": None,
            "temperature": None,
            "send_image": False,
            "use_visual_decision": False,
            "context_id": context_id,
            "subgoal": "đối chiếu điều kiện và thực hiện bước nhạy cảm",
            "reason": "bước nhiều ràng buộc hoặc có cảnh báo cần model cân bằng",
        }

    return {
        "model": "gemini-3.1-flash-lite",
        "reasoning_effort": "none",
        "max_output_tokens": None,
        "temperature": None,
        "send_image": False,
        "use_visual_decision": False,
        "context_id": context_id,
        "subgoal": "đọc nhãn và điều hướng cơ bản",
        "reason": "bước đọc nhãn dùng gemini-3.1-flash-lite gọn nhanh và tiết kiệm",
    }
