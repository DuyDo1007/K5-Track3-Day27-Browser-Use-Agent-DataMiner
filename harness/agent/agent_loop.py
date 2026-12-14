"""Mô-đun [6] — Vòng suy luận 1 bước gọi LLM thật có đo lường (`harness/agent/agent_loop.py`)."""
from __future__ import annotations

from typing import Any, Callable, Mapping

from harness.runtime.models_catalog import cheapest_chat_model
from harness.runtime.types import Snapshot, StepContext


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
    _ = snapshot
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
        return dict(parsed)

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
            return dict(repaired)
    return None
