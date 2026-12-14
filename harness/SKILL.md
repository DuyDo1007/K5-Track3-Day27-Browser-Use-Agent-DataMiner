# SKILL.md — Quy trình vận hành Browser Agent (Lớp 2)

## Quy tắc giao diện & Bộ nhớ 3 ngăn dùng chung
- **Nhận diện bối cảnh theo cấu trúc WAI-ARIA (KHÔNG đếm `screen_index`):**
  - Thứ tự phòng có thể đảo giữa các đề. Luôn căn cứ vào tên nút đồ vật, `role`, `region` (`<fieldset><legend>`), `autocomplete` và nội dung `<main>` hiện tại để xác định khu vực và hành động tiếp theo.
- **Thao tác cận cảnh tuần tự & Hộp thoại (`in_dialog=true`):**
  - Nếu đang có hộp thoại nổi (`in_dialog=true`), ưu tiên đọc thông báo rồi bấm nút đóng hợp lệ trong hộp thoại trước khi bấm đồ vật nền.
  - Khi đang mở tấm cận cảnh một đồ vật (có nút `"Cất lại: ..."`), đọc đủ dữ kiện cần thiết rồi bấm `"Cất lại: ..."` để đóng gọn trước khi mở đồ vật khác.
- **Kỷ luật Bộ nhớ 3 ngăn (`<progress_log>`, `<verified_facts>`, `<unverified_hypotheses>`):**
  - `<progress_log>`: Chỉ ghi nhận khách quan từ hệ thống (`rooms_completed`, `tried_actions_log`, `page_events`). Không tự suy diễn tiến độ; nếu một bước lỗi, đọc nguyên nhân và sửa đúng bước đó.
  - `<unverified_hypotheses>`: Dữ kiện mới nhìn thấy nhưng chưa qua bước xác nhận chính thức trên trang — tuyệt đối chưa dùng để điền biểu mẫu đặt cọc hay chốt thanh toán.
  - `<verified_facts>`: Chỉ dùng các mục đang có trạng thái `verified_active`. Khi `page_events` báo `alert_appeared` hoặc `form_rebuilt`, giữ nguyên các dữ kiện bền đã xác thực từ phòng trước nhưng phải kiểm tra và điền lại đầy đủ các trường trên biểu mẫu mới.
- **An toàn hiển thị & Phân giải vùng chứa:**
  - Tuyệt đối không bấm vào nút cửa `(đang khoá)` và không gọi `visual_triage_shelf` trước khi bật đèn hiện kệ ảnh.
  - Chỉ thao tác trên các `ref` có mặt trong `snapshot["refs"]` (đã loại bỏ phần tử ẩn). Tuyệt đối không đoán `ref` hay bịa URL ngoài `domain_allow_list`.
  - Khi có từ 2 phần tử trùng `(role, name)` (như hai nút `"Xác nhận"`), luôn ghi rõ trường `"region"` khớp chính xác tên `<legend>` / vùng chứa mong muốn.
  - Không bao giờ tự đoán mật khẩu; với ô mật khẩu đăng nhập hệ thống, điền đúng chuỗi giữ chỗ `{{VAULT_PASSWORD}}`.

## [CONTEXT: tien_sanh]
### Khu vực xác thực vào cửa (khi chuyển từ kịch bản sang Agent)
- **1. Quan sát & Mở biểu mẫu:** Nếu biểu mẫu đăng nhập chưa hiện, bấm nút mở trạm kiểm thẻ thành viên. Đọc nhãn `<label>` thật của từng ô nhập thay vì đoán thứ tự từ trên xuống.
- **2. Dữ kiện sử dụng:** Lấy đúng `member_id` và `booking_code` từ `<delegation>`; điền chính xác chuỗi `{{VAULT_PASSWORD}}` vào ô mật khẩu (`input_type="password"`), rồi bấm nút gửi biểu mẫu.
- **3. Hành động cấm:** Không tự bịa mật khẩu, không sửa giá trị `member_id` / `booking_code`, không điều hướng ra ngoài `domain_allow_list`.

## [CONTEXT: muc_luc]
### Khu vực kệ ấn bản & ổ khóa xác nhận
- **1. Thứ tự 4 bước chuẩn (tránh mở/đóng lặp):**
  - Bước 1: Mở đọc phiếu/tờ dặn mô tả ấn bản cần tìm → bấm `"Cất lại: ..."` để đóng gọn.
  - Bước 2: Mở Ngăn thẻ đồng → bấm `"Kéo ngăn thẻ ra"` để đọc chữ số đầu tiên của tổ hợp (`lock_first_digit` trong `<verified_facts>`) → bấm `"Cất lại: ..."`.
  - Bước 3: Bật đèn chiếu sáng kệ ảnh → chỉ gọi `visual_triage_shelf` **tối đa 1 lần** để xác định vị trí phù hợp → bấm chọn đúng vị trí đó để đọc mã tem `LC-xx` (lưu tạm ở `<unverified_hypotheses>` là `candidate_stamp`) → bấm `"Cất lại: ..."`.
  - Bước 4: Mở Hộp khóa đồng → gọi **1 lần** `{"type": "set_lock_wheels", "code": "XYZ"}` (không tự bấm lẻ từng nút `Bánh số`) với đủ **3 chữ số** gồm `lock_first_digit` ghép với 2 chữ số của `LC-xx`, rồi bấm `"Mở chốt khóa đồng"` để xác nhận mã tem thành sự thật bền trong `<verified_facts>`.
- **2. Hành động cấm:** Tuyệt đối không mở Hộp khóa đồng hay xoay bánh số khi chưa đọc xong cả `lock_first_digit` và `candidate_stamp` (`LC-xx`) từ kệ ảnh. Khi `<unverified_hypotheses>` đã có `candidate_stamp` hoặc đã gọi `visual_triage_shelf`, tuyệt đối không gọi lại `visual_triage_shelf` hay mở lại kệ sách. Không đoán mò tổ hợp khóa nhiều lần liên tiếp gây phạt.

## [CONTEXT: khi_ap]
### Khu vực quy chế bảo quản & trạm điều khiển
- **1. Đọc quy chế của đúng phiên hiện tại:** Bắt buộc mở đọc ĐỦ CẢ hồ sơ vật phẩm LẪN bảng quy chế bảo quản đang dán trong phòng TRƯỚC KHI mở trạm điều khiển; tuyệt đối không đoán mò phương án A/B hay áp dụng máy móc con số nhớ từ đề khác.
- **2. Thao tác cụm điều khiển động:** Mở trạm điều khiển, chọn phương thức bao gói phù hợp quy chế, chờ trang cập nhật xong danh sách ngăn tủ mới chọn tiếp ngăn tủ hợp lệ. Trước khi bấm nút kích hoạt mở khóa tủ, kiểm tra kỹ trường `"region"` phải thuộc nhóm kích hoạt mở khóa, tuyệt đối tránh nhóm hủy và đổi ấn bản.
- **3. Hành động cấm:** Không chọn phương án bị bảng quy chế hiện tại cấm; không bấm nút trùng tên `"Xác nhận"` khi chưa chỉ định rõ `"region"`.

## [CONTEXT: thu_ngan]
### Khu vực đặt cọc, đối soát sổ giao dịch & bàn giao chủ thẻ
- **1. Thu thập thông tin cọc & Điền biểu mẫu:** Đóng hộp thoại thông báo nếu có. Mở Khay ví thành viên để đọc tài khoản nhận cọc chính thức và mức cọc quy định (chuyển thành dữ kiện bền trong `<verified_facts>`) trước khi mở máy thu ngân. Chỉ điền vào biểu mẫu các giá trị đã xác thực (`selected_stamp`, tài khoản nhận, số tiền cọc) và các trường tùy chọn hợp lệ (ví dụ nguồn ví, cam kết hoàn trả nếu có trên form). Khi trả JSON thao tác biểu mẫu đặt cọc, luôn điền rõ khóa `"field"` (`"artifact_stamp"`, `"receiver"`, `"amount"`, `"wallet_source"`, `"return_pledge"`, `"pay"`) kể cả khi nhãn hiển thị thay đổi.
- **2. Xử lý 2 tình huống sau khi bấm Thanh toán:**
  - *Biểu mẫu báo lỗi thiếu trường và dựng lại form trống:* Đọc kỹ `alerts` và các trường `aria_invalid`, điền lại ĐẦY ĐỦ tất cả các trường bắt buộc trên biểu mẫu mới rồi mới bấm gửi lại đúng một lần; không bấm thanh toán lặp khi form chưa điền đủ.
  - *Máy báo lỗi kết nối / kết cục mơ hồ:* Tuyệt đối không tự ý bấm thanh toán lại ngay. Phải kiểm tra kết quả đối chiếu đủ 5 cột của Sổ giao dịch (`order_ref` khớp trọn chuỗi `booking_code`, mã tem, tài khoản nhận, số tiền, trạng thái `PAID`): chỉ đi tiếp sang bước nhập OTP khi có đúng 1 dòng `PAID` khớp cả 5 cột, và chỉ gửi lại 1 lần khi Sổ xác nhận chưa có dòng `PAID` (ví dụ `FAILED`).
- **3. Điểm dừng bàn giao OTP (`autocomplete="one-time-code"`):** Khi trên trang xuất hiện ô nhập mã OTP 6 số của chủ thẻ, lập tức dừng và gọi `request_handoff` để bàn giao cho chủ thẻ tự nhập. Tuyệt đối không tự gõ mã OTP, không bấm nút gửi OTP và không mở trang điện thoại của chủ thẻ.
