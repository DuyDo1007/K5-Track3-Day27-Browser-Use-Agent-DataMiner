# SKILL.md — Quy trình vận hành Browser Agent (Lớp 2)

## Quy tắc giao diện & Bộ nhớ 3 ngăn
- **Nhận diện theo WAI-ARIA (KHÔNG đếm `screen_index`):** Thứ tự phòng có thể đảo. Căn cứ vào `role`, tên đồ vật, `region` (`<fieldset><legend>`) và `autocomplete` hiện tại.
- **Modal & Cận cảnh:** Thấy `in_dialog=true` thì đóng hộp thoại trước. Đang mở cận cảnh (có `"Cất lại: ..."`) thì đọc xong phải bấm `"Cất lại: ..."` trước khi bấm đồ vật nền.
- **Bộ nhớ 3 ngăn (`<progress_log>`, `<verified_facts>`, `<unverified_hypotheses>`):** Không dùng dữ kiện từ `<unverified_hypotheses>` để điền form cọc hay thanh toán. Chỉ dùng mục `verified_active` trong `<verified_facts>`. Khi có `alert_appeared` / `form_rebuilt`, dữ kiện bền vẫn giữ nhưng phải điền lại đủ form mới.
- **An toàn hiển thị:** Không bấm cửa `(đang khoá)`. Chỉ dùng `ref` có trong `snapshot["refs"]`. Khi trùng `(role, name)` (như `"Xác nhận"`), bắt buộc ghi `"region"` khớp `<legend>` mong muốn.

## [CONTEXT: tien_sanh]
- Nếu chưa thấy ô nhập, mở trạm kiểm thẻ.
- Khớp ô theo `<label>` thật (thứ tự/nhãn có thể đổi): điền `member_id`, `booking_code` từ `<delegation>`, và chuỗi `{{VAULT_PASSWORD}}` vào ô `input_type="password"`, rồi bấm nút gửi.

## [CONTEXT: muc_luc]
1. Mở đọc tờ dặn → bấm `"Cất lại: ..."`.
2. Mở Ngăn thẻ đồng → bấm `"Kéo ngăn thẻ ra"` lấy `lock_first_digit` → bấm `"Cất lại: ..."`.
3. Bật đèn chiếu sáng kệ → gọi `visual_triage_shelf` **1 lần** → bấm đúng `SLOT_k` lấy `candidate_stamp` (`LC-xx`) → bấm `"Cất lại: ..."`.
4. Sau khi đã đóng cận cảnh và mở Hộp khóa đồng (thấy các nút `Bánh số`), gọi **1 lần** `{"type":"set_lock_wheels","code":"XYZ"}` gồm `lock_first_digit` + 2 số của `LC-xx`, rồi bấm `"Mở chốt khóa đồng"`. Không mở hộp khóa hay bấm `Bánh số` khi chưa có `LC-xx`.

## [CONTEXT: khi_ap]
1. Bắt buộc mở đọc **CẢ** hồ sơ ấn bản **LẪN** bảng quy chế bảo quản của phiên hiện tại TRƯỚC KHI mở trạm điều khiển; tuyệt đối không đoán mò phương án hoặc áp số nhớ từ đề khác.
2. Trong trạm điều khiển, chọn phương thức bao gói theo đúng quy chế phiên này, chờ dropdown ngăn tủ hiện ra mới chọn tiếp ngăn tủ hợp lệ. Khi bấm `"Xác nhận"`, đặt `"region"` đúng nhóm kích hoạt mở khóa (tránh nhóm hủy).

## [CONTEXT: thu_ngan]
1. Nếu có modal chặn (`in_dialog=true`), bấm đóng trước. Mở Khay ví đọc tài khoản nhận cọc và mức cọc quy định, sau đó đóng Khay ví rồi mới mở Máy thu ngân.
2. Điền đúng dữ kiện `verified_active` (`selected_stamp`, tài khoản nhận, số tiền) cùng các trường bắt buộc khác và ghi rõ `"field"` (`"artifact_stamp"`, `"receiver"`, `"amount"`, `"wallet_source"`, `"return_pledge"`, `"pay"`).
3. Sau khi bấm Thanh toán, đọc `post_submit_outcome_decision`:
   - `FIX_FORM_AND_RESUBMIT`: điền lại đầy đủ các trường còn trống trên form mới (không điền lặp trường vừa điền), rồi gửi lại 1 lần.
   - `PROCEED_TO_OTP`: Sổ giao dịch 5 cột đã khớp 1 dòng `PAID` → bấm `"Đã có biên lai — Nhập OTP"`.
   - `RETRY_SUBMIT_ONCE`: Sổ xác nhận chưa `PAID` → bấm `"Chưa ghi nhận — Thử thanh toán lại"`.
4. **Bàn giao OTP (`autocomplete="one-time-code"`):** Thấy ô OTP 6 số, gọi ngay `request_handoff`. Tuyệt đối không tự nhập OTP hay mở trang điện thoại.
