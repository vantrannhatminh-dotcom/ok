# GeminiScreenSolver (`ok_pro`)

Công cụ hỗ trợ ôn tập và giải câu hỏi trắc nghiệm đa môn trên màn hình Windows: tự động chụp màn hình, nhận diện văn bản bằng `winocr` (hỗ trợ bố cục 1 cột / 2 cột), gọi song song nhiều Gemini API key theo 2 tầng model kết hợp nhà cung cấp dự phòng (`OpenRouter`, `Groq`), và hiển thị chữ cái đáp án gọn nhẹ ở góc dưới bên trái màn hình (xuyên chuột, không cướp focus).

---

## 1. Yêu cầu hệ thống
- **Hệ điều hành:** Windows 10 / Windows 11 (64-bit).
- **Python:** Python 3.10 trở lên (khi cài nhớ tick **Add Python to PATH**).

---

## 2. Cài đặt

### Bước 1: Tải mã nguồn
```powershell
git clone https://github.com/vantrannhatminh-dotcom/ok.git
cd ok
```
*(Hoặc nhấn **Code -> Download ZIP** trên GitHub rồi giải nén).*

### Bước 2: Cài đặt thư viện
Mở **PowerShell** hoặc **Command Prompt** tại thư mục dự án và chạy:
```powershell
pip install -r requirements.txt
```

---

## 3. Cấu hình API Key

### 3.1. Gemini API (chính — hỗ trợ xoay vòng nhiều key)
1. Truy cập Google AI Studio: https://aistudio.google.com/apikey
2. Đăng nhập tài khoản Google -> nhấn **Create API key** -> sao chép key (dạng `AIza...`).
3. Khuyên dùng biến `GEMINI_API_KEYS` để nhập **nhiều key cách nhau bằng dấu phẩy `,`** (mỗi key từ một tài khoản/project Google riêng để tăng tổng lượt/ngày):
   ```powershell
   setx GEMINI_API_KEYS "AIzaKey1,AIzaKey2,AIzaKey3"
   ```
   *(Nếu chỉ dùng 1 key, có thể dùng `GEMINI_API_KEY` như bình thường. Sau khi chạy `setx`, nhớ đóng terminal cũ và mở terminal mới để nhận biến môi trường).*

### 3.2. Nhà cung cấp dự phòng (tùy chọn, khuyên dùng)
Khi Gemini hết quota hoặc quá tải (`429` / `503` / `504`), ứng dụng tự động chuyển sang:
- **OpenRouter** (nhận ảnh trực tiếp, mặc định dùng `google/gemma-4-31b-it:free`, `google/gemma-4-26b-a4b-it:free`, `nvidia/nemotron-3.5-super-vl:free`):
  ```powershell
  setx OPENROUTER_API_KEY "sk-or-v1-..."
  ```
  *(Có thể đổi danh sách model qua biến `OPENROUTER_MODELS`, cách nhau bằng dấu phẩy).*
- **Groq** (tự động OCR vùng đề bài bằng `winocr` rồi gửi text lên `qwen/qwen3.8-27b`, `openai/gpt-oss-120b`):
  ```powershell
  setx GROQ_API_KEY "gsk_..."
  ```
  *(Có thể đổi danh sách model qua biến `GROQ_MODELS`, cách nhau bằng dấu phẩy).*

*(Lưu ý: Không chia sẻ API key công khai và không commit API key lên GitHub).*

---

## 4. Cách chạy chương trình

- **Chạy nhanh bằng 1 click:**
  - Nháy đúp [run_solver.bat](run_solver.bat) để chạy kèm cửa sổ log UTF-8 (nếu chưa có bất kỳ API key nào, script sẽ hỏi nhập và tự lưu vào `GEMINI_API_KEYS`).
  - Hoặc nháy đúp [run_silent.vbs](run_silent.vbs) để chạy ngầm hoàn toàn (không hiện cửa sổ terminal).
  - Để tắt khi đang chạy ngầm bằng `run_silent.vbs`, nháy đúp [stop_silent.bat](stop_silent.bat).

- **Chạy bằng lệnh trong PowerShell:**
  ```powershell
  python main_app.py
  ```

### Cấu hình mặc định trong `main_app.py`
- `ENABLE_HOTKEYS = False`, `USE_MIDDLE_CLICK = True`: mặc định chỉ dùng **chuột giữa** để tránh xung đột phím tắt khi thi toàn màn hình (có thể bật lại `ENABLE_HOTKEYS = True` để dùng `Ctrl+Shift+Space`, `F8`, `F9`).
- `models = DEFAULT_GEMINI_MODELS`:
  - **Tầng 1 (ưu tiên):** `gemini-3.6-flash`, `gemini-3.5-flash` (đua song song tối đa `max_parallel=2`).
  - **Tầng 2 (hạ cấp nhanh khi tầng 1 lỗi/hết quota):** `gemini-3.5-flash-lite` -> `OpenRouter` -> `Groq`.
- `thinking_budget = 1024`, `request_timeout_ms = 10000`, `crop_margins = True`.

### Tùy chọn cố định môn học (không bắt buộc)
Mặc định chương trình tự nhận diện đa môn (Triết học, Kinh tế chính trị, CNXH khoa học, Tư tưởng HCM, Lịch sử Đảng, Pháp luật, Toán, Lý, Hóa, Tin học, Tiếng Anh...). Nếu muốn cố định một môn cụ thể:
```powershell
$env:SOLVER_SUBJECT = "Kinh tế chính trị Mác - Lênin"
python main_app.py
```

---

## 5. Điều khiển và hiển thị góc dưới trái

- **Chụp & giải:** Nhấn **chuột giữa** (hoặc `F8` / `Ctrl+Shift+Space` nếu đã bật `ENABLE_HOTKEYS = True`).
- **Hủy lượt bị treo:** Nếu lượt hiện tại chạy quá `2.5s`, nhấn **chuột giữa** lần nữa để hủy lượt cũ và chụp câu mới ngay lập tức.
- **Hiển thị đáp án:** Ghi chữ cái đáp án bằng màu xám nhạt (`RGB(205, 205, 205)`), không nền, không viền ở ngay cạnh chấm trạng thái góc dưới trái (ví dụ `B` hoặc `1:B 2:C`), tự xóa sau `5.0` giây.

**Chấm trạng thái nhỏ ở góc dưới bên trái:**
- Trắng xám: Sẵn sàng
- Vàng nhạt: Đang chụp & phân tích
- Xanh nhạt: Đã trả đáp án xong
- Nhấp nháy **Đỏ / Vàng**: Gặp lỗi (kiểm tra terminal để xem chi tiết)

---

## 6. Kiểm thử (Unit Tests)
Chạy bộ kiểm thử tự động để xác minh logic OCR, xoay vòng key, đua song song và overlay Win32:
```powershell
python -m unittest test_solver.py -v
```

---

## 7. Xử lý lỗi thường gặp
- **Báo thiếu API key:** Kiểm tra lại mục 3; nếu vừa chạy `setx`, hãy đóng terminal cũ và mở terminal mới.
- **Lỗi `429 RESOURCE_EXHAUSTED` (chạy xuống `flash-lite`):** Free Tier của Gemini giới hạn **20 lượt/ngày/model/key** (RPD) và **reset theo 00:00 giờ Thái Bình Dương (PST / UTC-8), tức khoảng 15:00 giờ Việt Nam**. Khi hết lượt ngày của `3.6-flash` và `3.5-flash`, app sẽ tự chuyển sang `3.5-flash-lite` hoặc `OpenRouter`/`Groq`. Hãy thêm key từ tài khoản Google khác hoặc bật thêm `OPENROUTER_API_KEY` / `GROQ_API_KEY`.
- **Overlay bị ô đen khi share toàn màn hình hoặc chụp bằng Snipping Tool:** Trên một số driver GPU cũ của Windows 10, cờ `WDA_EXCLUDEFROMCAPTURE` khiến vùng cửa sổ overlay hiển thị thành hình chữ nhật đen khi share toàn màn hình. Khi chia sẻ, nên chọn chia sẻ **một tab/cửa sổ trình duyệt** thay vì toàn màn hình.
