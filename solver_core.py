"""Core OCR (1-column & 2-column winocr) and Gemini quiz solver logic."""

import asyncio
import ctypes
import json
import os
import re
import threading
import time

import keyboard
import mss
import winocr
from PIL import Image, ImageGrab
from google import genai
from google.genai import types

from overlay import NativeOverlay, user32

# ================= PROMPT & SCHEMA =================
DEFAULT_SUBJECT = os.environ.get("SOLVER_SUBJECT", "").strip()


def build_prompt(subject=None):
    subject_line = (
        f"Môn học / lĩnh vực: {subject.strip()}."
        if subject and subject.strip()
        else "Môn học / lĩnh vực: Tự động nhận diện chính xác từ nội dung từng câu hỏi trên ảnh "
             "(ví dụ: Triết học Mác - Lênin, Kinh tế chính trị, Pháp luật, Toán, Lý, Hóa, Sinh, "
             "Tin học/Lập trình, Tiếng Anh, Y Dược, Tài chính - Kế toán, v.v.)."
    )
    return (
        "Ảnh chụp màn hình một phần trang đề thi trắc nghiệm đa môn.\n"
        f"{subject_line}\n"
        "Bỏ qua thanh điều hướng chứa các ô số câu hỏi (bên phải/trái), thanh công cụ trình duyệt và thanh tác vụ.\n\n"
        "QUY TẮC BẮT BUỘC:\n"
        "1. CHỈ GIẢI các câu hỏi hiển thị ĐẦY ĐỦ 100% cả phần câu dẫn lẫn TẤT CẢ các phương án lựa chọn trên ảnh. "
        "BỎ QUA HOÀN TOÀN bất kỳ câu hỏi nào bị cắt mất chữ ở mép trên hoặc mép dưới màn hình.\n"
        "2. Đọc kỹ đề và xác định đúng ngữ cảnh chuyên môn:\n"
        "   - Chú ý đặc biệt các từ phủ định/loại trừ ('không', 'không phải', 'ngoại trừ', 'sai', 'khác với', 'trừ', 'NOT', 'EXCEPT', 'FALSE').\n"
        "   - Với câu hỏi tính toán/logic/lập trình: tính toán hoặc chạy từng bước cụ thể.\n"
        "   - Với câu hỏi lý thuyết/khoa học xã hội/luật/ngoại ngữ: đối chiếu đúng khái niệm, định lý, điều luật, ngữ pháp chuẩn.\n"
        "3. Trong trường 'analysis', BẮT BUỘC phải phân tích loại trừ TỪNG phương án A, B, C, D "
        "(nêu rõ vì sao từng phương án sai và vì sao phương án chọn đúng) TRƯỚC KHI chốt đáp án.\n"
        "4. Chỉ sau khi phân tích xong ở 'analysis' mới điền chữ cái đáp án đúng nhất ('A', 'B', 'C', hoặc 'D') vào 'letter'. "
        "Nếu trang web chỉ có nút tròn radio không in chữ cái, quy ước từ trên xuống dưới (hoặc trái sang phải, trên xuống dưới) là A, B, C, D.\n"
        "5. Trường 'box' là tọa độ chuẩn hóa [ymin, xmin, ymax, xmax] (0-1000) bao quanh ký tự đáp án ('A.', 'B.', ...) "
        "hoặc nút tròn radio của phương án đúng.\n\n"
        "Trả về JSON thuần đúng cấu trúc."
    )


PROMPT = build_prompt(DEFAULT_SUBJECT or None)

RESPONSE_SCHEMA = types.Schema(
    type=types.Type.OBJECT,
    properties={
        "answers": types.Schema(
            type=types.Type.ARRAY,
            items=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "cau": types.Schema(type=types.Type.INTEGER),
                    "analysis": types.Schema(type=types.Type.STRING),
                    "letter": types.Schema(
                        type=types.Type.STRING,
                        enum=["A", "B", "C", "D"],
                    ),
                    "box": types.Schema(
                        type=types.Type.ARRAY,
                        items=types.Schema(type=types.Type.NUMBER),
                    ),
                },
                required=["cau", "analysis", "letter", "box"],
            ),
        )
    },
    required=["answers"],
)

# Regex patterns for winocr tokens
QUESTION_WORD_RE = re.compile(
    r"^(?:[CcGgOo][aàáảãạăằắẳẵặâầấẩẫậäåeèéêëuùúủũụưừứửữựü]\S{0,2}|[Qq]uestion)\s*(\d{1,3})\b"
)
NUMERIC_HEADER_RE = re.compile(r"^(\d{1,3})[.):]$")
OPTION_TOKEN_RE = re.compile(r"^\(?([A-Da-d])[.):](?:$|(?=\S))")
SINGLE_LETTER_RE = re.compile(r"^\(?([A-Da-d])$")
STANDALONE_OPT_RE = re.compile(r"^([A-D])$")
PUNCT_ONLY_RE = re.compile(r"^[.):]+$")


# ================= SCREEN CAPTURE & OCR =================
def capture_screen():
    try:
        img = ImageGrab.grab(all_screens=False)
        if img.getbbox() is not None:
            return img.convert("RGB")
    except Exception:
        pass
    with mss.MSS() as sct:
        mon = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
        shot = sct.grab(mon)
        return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")


def ocr_words(img, ocr_langs=("vi", "en-US")):
    """Run winocr and return flat list of word dicts with x, y, w, h."""
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    result = None
    try:
        for lang in ocr_langs:
            try:
                result = loop.run_until_complete(winocr.recognize_pil(img, lang=lang))
                if result and result.lines:
                    break
            except Exception:
                continue
    finally:
        loop.close()

    words = []
    if not (result and result.lines):
        return words

    for line in result.lines:
        for w in line.words:
            text = (w.text or "").strip()
            if not text:
                continue
            words.append({
                "text": text,
                "x": float(w.bounding_rect.x),
                "y": float(w.bounding_rect.y),
                "w": float(w.bounding_rect.width),
                "h": float(w.bounding_rect.height),
            })
    return words


def _detect_content_limit_x(words, screen_width):
    """Detect right-side question navigation sidebar and exclude it."""
    if not words or screen_width <= 0:
        return screen_width
    right_cutoff = screen_width * 0.78
    right_words = [w for w in words if w["x"] >= right_cutoff]
    if len(right_words) >= 4:
        digit_like = sum(1 for w in right_words if re.fullmatch(r"\d{1,2}", w["text"]))
        if digit_like / len(right_words) >= 0.5:
            return right_cutoff
    return screen_width


def _cluster_rows(words):
    """Cluster words in a single column into visual horizontal rows."""
    if not words:
        return []
    sorted_words = sorted(words, key=lambda w: (w["y"] + w["h"] * 0.5, w["x"]))
    rows = []
    current_row = [sorted_words[0]]
    row_yc = sorted_words[0]["y"] + sorted_words[0]["h"] * 0.5
    row_h = max(8.0, sorted_words[0]["h"])

    for w in sorted_words[1:]:
        yc = w["y"] + w["h"] * 0.5
        tol = max(6.0, 0.55 * max(row_h, w["h"]))
        if abs(yc - row_yc) <= tol:
            current_row.append(w)
            n = len(current_row)
            row_yc = row_yc + (yc - row_yc) / n
            row_h = max(row_h, w["h"])
        else:
            current_row.sort(key=lambda item: item["x"])
            rows.append(current_row)
            current_row = [w]
            row_yc = yc
            row_h = max(8.0, w["h"])

    if current_row:
        current_row.sort(key=lambda item: item["x"])
        rows.append(current_row)
    return rows


def _detect_column_split(words, content_width):
    """Return split_x if the page has a 2-column question layout, else None."""
    if not words or content_width <= 0:
        return None

    mid_lo = content_width * 0.42
    mid_hi = content_width * 0.58
    # Count words whose bounding box spans across the center band
    spanning = sum(
        1 for w in words
        if w["x"] < mid_lo and (w["x"] + w["w"]) > mid_hi
    )
    if spanning > max(2, len(words) * 0.03):
        return None

    # Find best vertical gutter in [0.42, 0.58] * content_width
    best_x = content_width * 0.5
    min_crossings = None
    steps = 16
    for i in range(steps + 1):
        cand_x = mid_lo + (mid_hi - mid_lo) * (i / steps)
        crossings = sum(1 for w in words if w["x"] < cand_x < (w["x"] + w["w"]))
        if min_crossings is None or crossings < min_crossings:
            min_crossings = crossings
            best_x = cand_x

    if min_crossings is not None and min_crossings > max(2, len(words) * 0.02):
        return None

    left_words = [w for w in words if (w["x"] + w["w"] * 0.5) < best_x]
    right_words = [w for w in words if (w["x"] + w["w"] * 0.5) >= best_x]
    if len(left_words) < 6 or len(right_words) < 6:
        return None

    # Verify both sides actually contain question headers
    def has_question_header(col_words):
        for row in _cluster_rows(col_words):
            head_text = " ".join(w["text"] for w in row[:3])
            if QUESTION_WORD_RE.match(head_text):
                return True
            if row and NUMERIC_HEADER_RE.match(row[0]["text"]):
                return True
        return False

    if has_question_header(left_words) and has_question_header(right_words):
        return best_x
    return None


def _extract_option_markers(row, col_min_x, col_width):
    """Extract (letter, word) option markers from a row, supporting 1-col & 2-col options."""
    markers = []
    n = len(row)
    i = 0
    while i < n:
        w = row[i]
        text = w["text"].strip()
        letter = None
        consumed = 1

        m = OPTION_TOKEN_RE.match(text)
        if m:
            letter = m.group(1).upper()
        elif i + 1 < n:
            m_single = SINGLE_LETTER_RE.match(text)
            next_text = row[i + 1]["text"].strip()
            gap_next = row[i + 1]["x"] - (w["x"] + w["w"])
            if m_single and PUNCT_ONLY_RE.match(next_text) and gap_next <= max(10.0, w["h"] * 0.8):
                letter = m_single.group(1).upper()
                consumed = 2
            else:
                m_bare = STANDALONE_OPT_RE.match(text)
                if m_bare and gap_next >= max(8.0, w["h"] * 0.45):
                    letter = m_bare.group(1)

        if letter:
            if i == 0:
                is_valid_pos = True
            else:
                prev = row[i - 1]
                gap_prev = w["x"] - (prev["x"] + prev["w"])
                is_second_col = (w["x"] - col_min_x) > col_width * 0.25 and gap_prev > max(12.0, w["h"] * 0.7)
                is_valid_pos = gap_prev > max(18.0, w["h"] * 1.1) or is_second_col
            if is_valid_pos:
                markers.append((letter, w))

        i += consumed
    return markers


def build_option_index_from_words(words, screen_width):
    """Build {(question_num, letter): word_dict} for both 1-column and 2-column layouts."""
    if not words:
        return {}

    content_limit_x = _detect_content_limit_x(words, screen_width)
    content_words = [w for w in words if w["x"] < content_limit_x]
    if not content_words:
        return {}

    split_x = _detect_column_split(content_words, content_limit_x)
    if split_x is not None:
        columns = [
            [w for w in content_words if (w["x"] + w["w"] * 0.5) < split_x],
            [w for w in content_words if (w["x"] + w["w"] * 0.5) >= split_x],
        ]
        layout_name = "2 cột"
    else:
        columns = [content_words]
        layout_name = "1 cột"

    index = {}
    headers = []

    for col_words in columns:
        if not col_words:
            continue
        col_min_x = min(w["x"] for w in col_words)
        col_max_x = max(w["x"] + w["w"] for w in col_words)
        col_width = max(100.0, col_max_x - col_min_x)
        rows = _cluster_rows(col_words)
        current = None

        for row in rows:
            head_text = " ".join(w["text"] for w in row[:3])
            q_match = QUESTION_WORD_RE.match(head_text)
            if not q_match and (row[0]["x"] - col_min_x) < max(60.0, col_width * 0.12):
                m_num = NUMERIC_HEADER_RE.match(row[0]["text"].strip())
                if m_num and 1 <= int(m_num.group(1)) <= 200:
                    q_match = m_num

            if q_match:
                current = int(q_match.group(1))
                headers.append(current)
                # In case an option marker somehow appears on the same row far to the right,
                # skip checking the header token itself.
                continue

            if current is None:
                continue

            for letter, word in _extract_option_markers(row, col_min_x, col_width):
                index.setdefault((current, letter), word)

    print(f"-> OCR ({layout_name}) nhận diện câu: {sorted(set(headers))}; phương án: {len(index)}")
    return index


# ================= GEMINI CLIENT =================
def parse_json(raw_text):
    raw_text = re.sub(r"```(?:json)?", "", raw_text).replace("```", "").strip()
    try:
        return json.loads(raw_text)
    except json.JSONDecodeError:
        match = re.search(r"(\{.*\}|\[.*\])", raw_text, re.S)
        if not match:
            raise
        return json.loads(match.group(0))


def compute_crop_bounds(height, crop_margins=True):
    """Compute gentle top/bottom crop bounds so top 'Câu N' headers are preserved."""
    if crop_margins and height > 250:
        crop_top = min(24, height // 45)
        crop_bottom = max(crop_top + 100, height - 40)
        return crop_top, crop_bottom
    return 0, height


def ask_model(
    client,
    img,
    models,
    cooldown,
    cooldown_seconds=300,
    thinking_budget=4096,
    max_output_tokens=16384,
    crop_margins=True,
    subject=None,
):
    prompt = build_prompt(subject) if subject is not None else PROMPT
    last_error = "không có model khả dụng"
    w, h = img.size
    crop_top, crop_bottom = compute_crop_bounds(h, crop_margins=crop_margins)
    send_img = img.crop((0, crop_top, w, crop_bottom)) if (crop_top > 0 or crop_bottom < h) else img

    for model in models:
        if cooldown.get(model, 0) > time.time():
            print(f"[{model}] đang cooldown, bỏ qua")
            continue
        try:
            print(f"-> Đang gửi ảnh lên {model}...")
            cfg_kwargs = dict(
                temperature=0.0,
                response_mime_type="application/json",
                response_schema=RESPONSE_SCHEMA,
                max_output_tokens=max_output_tokens,
                http_options=types.HttpOptions(timeout=90000),
            )
            if "lite" not in model and thinking_budget > 0:
                cfg_kwargs["thinking_config"] = types.ThinkingConfig(
                    thinking_budget=thinking_budget
                )

            response = client.models.generate_content(
                model=model,
                contents=[send_img, prompt],
                config=types.GenerateContentConfig(**cfg_kwargs),
            )
            raw_text = response.text or ""
            data = parse_json(raw_text)

            if isinstance(data, dict):
                answers = data.get("answers")
                if answers is None:
                    for val in data.values():
                        if isinstance(val, list):
                            answers = val
                            break
            else:
                answers = data

            if isinstance(answers, list):
                crop_h = crop_bottom - crop_top
                for ans in answers:
                    if (
                        isinstance(ans, dict)
                        and isinstance(ans.get("box"), list)
                        and len(ans["box"]) == 4
                    ):
                        ymin, xmin, ymax, xmax = [float(v) for v in ans["box"]]
                        real_ymin = (ymin / 1000.0 * crop_h + crop_top) / h * 1000.0
                        real_ymax = (ymax / 1000.0 * crop_h + crop_top) / h * 1000.0
                        ans["box"] = [real_ymin, xmin, real_ymax, xmax]

                usage = (
                    response.usage_metadata.total_token_count
                    if response.usage_metadata
                    else "?"
                )
                print(f"[{model}] {usage} token | tìm thấy {len(answers)} câu")
                return answers, None

            print(f"[{model}] JSON lạ: {raw_text[:200]}")
            last_error = "model không trả về danh sách đáp án hợp lệ"
        except Exception as exc:
            error = str(exc)
            print(f"[{model}] lỗi: {error[:150]}")
            if "403" in error or "PERMISSION_DENIED" in error:
                return None, "API key bị từ chối (403)"
            if "429" in error:
                cooldown[model] = time.time() + cooldown_seconds
                last_error = "hết quota, model đã được tạm nghỉ"
            elif "503" in error:
                last_error = "máy chủ Gemini quá tải (503)"
            else:
                last_error = error[:100]
    return None, last_error


def resolve_dot_position(answer, index, width, height):
    """Resolve (x, y, h, source) using OCR index with Gemini box sanity fallback."""
    question = int(re.search(r"\d+", str(answer["cau"])).group())
    letter = str(answer.get("letter", "")).strip().upper()[:1]
    if letter not in ("A", "B", "C", "D"):
        return None

    ai_coords = None
    box = answer.get("box")
    if isinstance(box, list) and len(box) == 4:
        try:
            ymin, xmin, ymax, xmax = [float(v) for v in box]
            ai_coords = (
                int(xmin / 1000.0 * width),
                int(ymin / 1000.0 * height),
                max(8, int((ymax - ymin) / 1000.0 * height)),
            )
        except (TypeError, ValueError):
            ai_coords = None

    if (question, letter) in index:
        word = index[(question, letter)]
        ocr_x, ocr_y, ocr_h = int(word["x"]), int(word["y"]), max(8, int(word["h"]))
        # Sanity check against AI box if available to guard against OCR header drift
        if ai_coords is not None and abs(ocr_y - ai_coords[1]) > height * 0.28:
            x, y, h = ai_coords
            source = "AI*"
        else:
            x, y, h = ocr_x, ocr_y, ocr_h
            source = "OCR"
    elif ai_coords is not None:
        x, y, h = ai_coords
        source = "AI"
    else:
        return None

    x = max(0, min(x, width - 1))
    y = max(0, min(y, height - 1))
    h = max(8, min(h, height - y))
    return question, letter, x, y, h, source


# ================= CONTROLLER =================
class CombinedSolverApp:
    def __init__(
        self,
        api_key=None,
        models=("gemini-3.5-flash", "gemini-3.5-flash-lite"),
        hotkey_solve="ctrl+shift+space",
        hotkey_solve_alt="f8",
        hotkey_clear="f9",
        enable_hotkeys=True,
        use_middle_click=True,
        auto_hide_seconds=5.0,
        debounce_seconds=0.8,
        cooldown_seconds=300,
        ocr_langs=("vi", "en-US"),
        dot_color=(212, 212, 212),
        dot_size=6,
        status_size=6,
        processing_timeout_seconds=120,
        thinking_budget=4096,
        max_output_tokens=16384,
        crop_margins=True,
        subject=None,
    ):
        self.api_key = api_key or os.environ.get("GEMINI_API_KEY", "")
        self.client = genai.Client(api_key=self.api_key) if self.api_key else None
        self.models = list(models)
        self.hotkey_solve = hotkey_solve
        self.hotkey_solve_alt = hotkey_solve_alt
        self.hotkey_clear = hotkey_clear
        self.enable_hotkeys = enable_hotkeys
        self.use_middle_click = use_middle_click
        self.auto_hide_seconds = auto_hide_seconds
        self.debounce_seconds = debounce_seconds
        self.cooldown_seconds = cooldown_seconds
        self.ocr_langs = list(ocr_langs)
        self.processing_timeout_seconds = processing_timeout_seconds
        self.thinking_budget = thinking_budget
        self.max_output_tokens = max_output_tokens
        self.crop_margins = crop_margins
        self.subject = subject if subject is not None else (DEFAULT_SUBJECT or None)
        self.cooldown = {}

        self.overlay = NativeOverlay(
            dot_color=dot_color, dot_size=dot_size, status_size=status_size
        )
        self.busy = False
        self.lock = threading.Lock()
        self.watchdog_timer = None
        self.generation = 0
        self.last_trigger_time = 0.0

    def _is_current(self, generation):
        with self.lock:
            return generation == self.generation

    def _cancel_watchdog(self):
        if self.watchdog_timer:
            self.watchdog_timer.cancel()
            self.watchdog_timer = None

    def _watchdog_expired(self, generation):
        with self.lock:
            current = generation == self.generation and self.busy
        if current:
            print(
                f"⚠ Lượt hiện tại đã quá {self.processing_timeout_seconds}s; "
                "có thể OCR/Gemini đang bị nghẽn."
            )
            self.overlay.set_status("err")

    def clear(self):
        with self.lock:
            self.generation += 1
            self.busy = False
        self._cancel_watchdog()
        self.overlay.clear()
        self.overlay.set_status("idle")

    def trigger_solve(self):
        now = time.time()
        with self.lock:
            if now - self.last_trigger_time < self.debounce_seconds:
                return
            self.last_trigger_time = now
            self.generation += 1
            generation = self.generation
            self.busy = True

        self._cancel_watchdog()
        print(f"\n========== BẮT ĐẦU LƯỢT MỚI #{generation} ==========")
        self.overlay.clear()
        self.overlay.set_status("busy")
        self.watchdog_timer = threading.Timer(
            self.processing_timeout_seconds, self._watchdog_expired, args=(generation,)
        )
        self.watchdog_timer.daemon = True
        self.watchdog_timer.start()
        threading.Thread(target=self._worker, args=(generation,), daemon=True).start()

    def _worker(self, generation):
        try:
            self.overlay.hide_temporarily(wait=True)
            img = capture_screen()
            self.overlay.restore_visibility()

            if not self._is_current(generation):
                return

            width, height = img.size
            words = ocr_words(img, self.ocr_langs)
            if not self._is_current(generation):
                return
            index = build_option_index_from_words(words, width) if words else {}

            answers, error = ask_model(
                self.client,
                img,
                models=self.models,
                cooldown=self.cooldown,
                cooldown_seconds=self.cooldown_seconds,
                thinking_budget=self.thinking_budget,
                max_output_tokens=self.max_output_tokens,
                crop_margins=self.crop_margins,
                subject=self.subject,
            )
            if not self._is_current(generation):
                print(f"-> Bỏ kết quả của lượt cũ #{generation}; đã có ảnh mới.")
                return
            if answers is None:
                print(f"✖ Lỗi: {error}")
                self.overlay.set_status("err")
                return
            if not answers:
                print("⚠ Không tìm thấy câu hỏi trắc nghiệm trên màn hình.")
                self.overlay.set_status("err")
                return

            dots = []
            missing = []
            for answer in answers:
                if not self._is_current(generation):
                    return
                if not isinstance(answer, dict):
                    continue
                try:
                    resolved = resolve_dot_position(answer, index, width, height)
                except (KeyError, AttributeError, ValueError, TypeError):
                    continue
                if resolved is None:
                    if "cau" in answer:
                        missing.append(answer["cau"])
                    continue

                question, letter, x, y, h, source = resolved
                dots.append((x, y, h))
                reason = str(answer.get("analysis", ""))[:90]
                print(f"-> Câu {question}: {letter} [{source}] | {reason}")

            if not self._is_current(generation):
                return
            self.overlay.mark(dots, auto_hide_seconds=self.auto_hide_seconds)
            self.overlay.set_status("ok" if dots else "err")
            print(f"✔ Lượt #{generation}: đã đánh dấu {len(dots)}/{len(answers)} vị trí.")
            if missing:
                print(f"⚠ Không xác định được vị trí câu: {missing}")
        except Exception as exc:
            if self._is_current(generation):
                print(f"✖ Lỗi hệ thống: {exc}")
                self.overlay.set_status("err")
        finally:
            with self.lock:
                if generation == self.generation:
                    self.busy = False
                    self._cancel_watchdog()

    def mouse_loop(self):
        VK_MBUTTON = 0x04
        was_down = False
        while True:
            is_down = bool(user32.GetAsyncKeyState(VK_MBUTTON) & 0x8000)
            if is_down and not was_down:
                self.trigger_solve()
            was_down = is_down
            time.sleep(0.03)

    def run(self):
        if not self.client:
            raise SystemExit("Chưa đặt biến môi trường GEMINI_API_KEY.")
        if self.enable_hotkeys:
            keyboard.add_hotkey(self.hotkey_solve, self.trigger_solve)
            keyboard.add_hotkey(self.hotkey_solve_alt, self.trigger_solve)
            keyboard.add_hotkey(self.hotkey_clear, self.clear)
        if self.use_middle_click:
            threading.Thread(target=self.mouse_loop, daemon=True).start()
        print("Ứng dụng đã sẵn sàng.")
        if self.enable_hotkeys:
            print(f"Giải: {self.hotkey_solve.upper()} / {self.hotkey_solve_alt.upper()} / chuột giữa")
            print(f"Xóa: {self.hotkey_clear.upper()} | Tự xóa sau: {self.auto_hide_seconds}s")
        else:
            print("Chế độ chỉ dùng chuột giữa (đã tắt phím tắt bàn phím).")
            print(f"Giải: nhấn chuột giữa | Tự xóa sau: {self.auto_hide_seconds}s")
        self.overlay.set_status("idle")
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            self.clear()
            self.overlay.stop()
            print("Đã thoát ứng dụng.")
