# GeminiScreenSolver

Công cụ hỗ trợ ôn tập và đọc hiểu nội dung câu hỏi trắc nghiệm đa môn trên màn hình Windows: tự động chụp màn hình, nhận diện bố cục 1 cột / 2 cột bằng `winocr`, phân tích loại trừ từng phương án bằng Gemini API và đánh dấu bằng chấm tròn siêu nhỏ (xuyên chuột, không cướp focus, ẩn khi chia sẻ màn hình).

---

## 1. Yêu cầu hệ thống
- **Hệ điều hành:** Windows 10 / Windows 11 (64-bit).
- **Python:** Python 3.10 trở lên (khi cài nhớ tick **Add Python to PATH**).

---

## 2. Cài đặt

### Bước 1: Tải mã nguồn
- Cách 1: Nhấn nút **Code -> Download ZIP** trên GitHub rồi giải nén.
- Cách 2 (nếu có Git):
  ```powershell
  git clone <LINK_REPO_GITHUB_CUA_BAN>
  cd GeminiScreenSolver
  ```

### Bước 2: Cài đặt thư viện
Mở **PowerShell** hoặc **Command Prompt** tại thư mục `GeminiScreenSolver` và chạy:
```powershell
pip install -r requirements.txt
```

---

## 3. Lấy và cài đặt GEMINI_API_KEY

1. Truy cập Google AI Studio: https://aistudio.google.com/apikey
2. Đăng nhập tài khoản Google -> nhấn **Create API key** -> sao chép key (dạng `AIza...`).
3. Đặt biến môi trường `GEMINI_API_KEY` trên Windows:

- **Cách 1: Đặt vĩnh viễn (khuyên dùng)** — chạy 1 lần trong PowerShell rồi mở lại cửa sổ PowerShell mới:
  ```powershell
  setx GEMINI_API_KEY "DAN_API_KEY_CUA_BAN_VAO_DAY"
  ```
- **Cách 2: Đặt tạm thời cho phiên PowerShell hiện tại:**
  ```powershell
  $env:GEMINI_API_KEY = "DAN_API_KEY_CUA_BAN_VAO_DAY"
  ```

*(Lưu ý: Không chia sẻ API key công khai và không commit API key lên GitHub).*

---

## 4. Cách chạy chương trình

- **Chạy nhanh bằng 1 click (không cần mở VS Code/terminal):**
  - Nháy đúp [run_solver.bat](run_solver.bat) để chạy kèm cửa sổ log (nếu chưa có `GEMINI_API_KEY`, file sẽ hỏi để nhập và tự lưu luôn).
  - Hoặc nháy đúp [run_silent.vbs](run_silent.vbs) để chạy ngầm hoàn toàn (không hiện cửa sổ terminal, chỉ hiện chấm trạng thái ở góc dưới trái).

- **Hoặc chạy bằng lệnh trong PowerShell:**
```powershell
python main_app.py
```

File chạy chính là `main_app.py` (tự cắt mép nhẹ, suy luận sâu `thinking_budget=8192`, mặc định tắt phím tắt bàn phím để chỉ dùng chuột giữa khi thi toàn màn hình; có thể bật lại bằng `ENABLE_HOTKEYS = True` trong `main_app.py`).

### Tùy chọn cố định môn học (không bắt buộc)
Mặc định chương trình tự nhận diện đa môn (Triết học, Kinh tế chính trị, Pháp luật, Toán, Lý, Hóa, Tin học, Tiếng Anh...). Nếu muốn cố định một môn cụ thể:
```powershell
$env:SOLVER_SUBJECT = "Triết học Mác - Lênin"
python main_app.py
```

---

## 5. Phím tắt và đèn trạng thái

- **Chụp & giải:** `Ctrl + Shift + Space`, phím `F8`, hoặc **nhấn chuột giữa**.
- **Xóa dấu ngay lập tức:** `F9` (mặc định tự ẩn sau `5.0` giây).
- **Thoát chương trình:** Nhấn `Ctrl + C` trong cửa sổ terminal.

**Chấm trạng thái nhỏ ở góc dưới bên trái:**
- Trắng xám: Sẵn sàng
- Vàng nhạt: Đang nhận diện & phân tích
- Xanh nhạt: Đã đánh dấu xong
- Đỏ nhạt: Gặp lỗi (kiểm tra terminal để xem chi tiết)

---

## 6. Xử lý lỗi thường gặp
- **Báo thiếu `GEMINI_API_KEY`:** Kiểm tra lại bước 3; nếu vừa chạy `setx`, hãy đóng terminal cũ và mở terminal mới.
- **Phím tắt `F8` / `Ctrl+Shift+Space` không ăn trong một số app:** Thử chạy PowerShell bằng **Run as Administrator**, hoặc dùng **chuột giữa**.
- **Lỗi `429 RESOURCE_EXHAUSTED`:** Key miễn phí đã chạm giới hạn lượt/phút; chương trình sẽ tự chuyển sang model dự phòng hoặc đợi vài phút rồi thử lại.
