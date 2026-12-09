"""Core OCR (1-column & 2-column winocr) and Gemini quiz solver logic."""

import asyncio
import base64
import concurrent.futures
import ctypes
import io
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request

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
             "(ví dụ: Triết học Mác - Lênin, Kinh tế chính trị, CNXH khoa học, Tư tưởng HCM, "
             "Lịch sử Đảng, Pháp luật, Toán, Lý, Hóa, Sinh, Tin học/Lập trình, Tiếng Anh, "
             "Y Dược, Tài chính - Kế toán, v.v.)."
    )
    return (
        "Ảnh chụp màn hình một phần trang đề thi trắc nghiệm đa môn.\n"
        f"{subject_line}\n"
        "Bỏ qua thanh điều hướng chứa các ô số câu hỏi (bên phải/trái), thanh công cụ trình duyệt và thanh tác vụ.\n\n"
        "KIẾN THỨC CỐT LÕI CÁC MÔN LÝ LUẬN CHÍNH TRỊ (áp dụng khi nhận diện đúng môn):\n"
        "- Mâu thuẫn đối kháng vs không đối kháng: Mâu thuẫn giữa lao động làm thuê và giai cấp tư sản "
        "là mâu thuẫn ĐỐI KHÁNG (đối lập lợi ích kinh tế cơ bản), dù Nhà nước có chính sách hòa hợp.\n"
        "- Điều kiện chủ quan quyết định nhất của CMXHCN: sự trưởng thành của GCCN và Đảng Cộng sản "
        "lãnh đạo (mâu thuẫn LLSX-QHSX là điều kiện khách quan).\n"
        "- Phân phối trong CNXH: theo lao động; CNCS cao hơn mới là 'theo nhu cầu'.\n"
        "- Cương lĩnh 2011: đặc trưng tổng quát đầu tiên là 'Dân giàu, nước mạnh, dân chủ, công bằng, văn minh'.\n"
        "- Hình thái KT-XH phân kỳ trong học thuyết Mác: cộng sản chủ nghĩa (2 giai đoạn: CNXH và CNCS).\n"
        "- CNXH từ không tưởng thành khoa học: gắn với sự ra đời của chủ nghĩa Mác.\n"
        "- CNXH từ lý luận thành hiện thực: Cách mạng Tháng Mười Nga 1917.\n"
        "- Xuất phát điểm VN lên CNXH: nông nghiệp lạc hậu, bỏ qua chế độ TBCN.\n"
        "- Đặc điểm lớn nhất thời kỳ quá độ ở VN: từ nền sản xuất nhỏ phổ biến, không qua TBCN.\n"
        "- Kinh tế chính trị: Năng suất lao động tăng -> lượng giá trị 1 đơn vị hàng hóa GIẢM (tỷ lệ nghịch). "
        "Cường độ lao động tăng/giảm -> lượng giá trị 1 đơn vị hàng hóa KHÔNG ĐỔI (chỉ tổng lượng giá trị thay đổi).\n\n"
        "QUY TẮC BẮT BUỘC:\n"
        "1. CHỈ GIẢI các câu hỏi hiển thị ĐẦY ĐỦ 100% cả phần câu dẫn lẫn TẤT CẢ các phương án lựa chọn trên ảnh. "
        "BỎ QUA HOÀN TOÀN bất kỳ câu hỏi nào bị cắt mất chữ ở mép trên hoặc mép dưới màn hình.\n"
        "2. Đọc kỹ đề và xác định đúng ngữ cảnh chuyên môn:\n"
        "   - Chú ý đặc biệt các từ phủ định/loại trừ ('không', 'không phải', 'ngoại trừ', 'sai', 'khác với', 'trừ', 'NOT', 'EXCEPT', 'FALSE').\n"
        "   - Chú ý từ phân biệt: 'chủ yếu', 'quyết định nhất', 'đầu tiên', 'lớn nhất', 'tổng quát', 'trực tiếp', 'khách quan', 'chủ quan'.\n"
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


DEFAULT_GEMINI_MODELS = (
    "gemini-3.6-flash",
    "gemini-3.5-flash",
    "gemini-3.5-flash-lite",
)

DEFAULT_OPENROUTER_MODELS = (
    "google/gemma-4-31b-it:free",
    "google/gemma-4-26b-a4b-it:free",
    "nvidia/nemotron-3.5-super-vl:free",
)

DEFAULT_GROQ_MODELS = (
    "qwen/qwen3.8-27b",
    "openai/gpt-oss-120b",
)


def parse_api_keys(raw_value):
    """Parse comma/semicolon/newline-separated API keys, preserving order without duplicates."""
    if not raw_value:
        return []
    seen = set()
    keys = []
    for part in re.split(r"[,;\r\n]+", str(raw_value)):
        k = part.strip()
        if k and k not in seen:
            seen.add(k)
            keys.append(k)
    return keys


def build_fallback_providers(
    openrouter_key=None,
    openrouter_models=DEFAULT_OPENROUTER_MODELS,
    groq_key=None,
    groq_models=DEFAULT_GROQ_MODELS,
):
    """Build list of OpenAI-compatible fallback vision providers from env/args."""
    providers = []
    or_key = (openrouter_key if openrouter_key is not None else os.environ.get("OPENROUTER_API_KEY", "")).strip()
    if or_key:
        env_or_models = parse_api_keys(os.environ.get("OPENROUTER_MODELS", ""))
        providers.append(
            {
                "name": "openrouter",
                "url": "https://openrouter.ai/api/v1/chat/completions",
                "api_key": or_key,
                "models": tuple(env_or_models) if env_or_models else tuple(openrouter_models),
                "headers": {
                    "HTTP-Referer": "https://localhost/GeminiScreenSolver",
                    "X-Title": "ScreenSolver",
                },
            }
        )

    gq_key = (groq_key if groq_key is not None else os.environ.get("GROQ_API_KEY", "")).strip()
    if gq_key:
        env_gq_models = parse_api_keys(os.environ.get("GROQ_MODELS", ""))
        providers.append(
            {
                "name": "groq",
                "url": "https://api.groq.com/openai/v1/chat/completions",
                "api_key": gq_key,
                "models": tuple(env_gq_models) if env_gq_models else tuple(groq_models),
                "text_only": True,
                "headers": {},
            }
        )
    return providers


def compute_crop_bounds(height, crop_margins=True):
    """Compute gentle top/bottom crop bounds so top 'Câu N' headers are preserved."""
    if crop_margins and height > 250:
        crop_top = min(24, height // 45)
        crop_bottom = max(crop_top + 100, height - 40)
        return crop_top, crop_bottom
    return 0, height


def prepare_send_image(img, crop_margins=True, max_dim=1600, jpeg_quality=85):
    """Crop margins, resize if oversized, and encode as JPEG bytes for fast upload."""
    w, h = img.size
    crop_top, crop_bottom = compute_crop_bounds(h, crop_margins=crop_margins)
    send_img = img.crop((0, crop_top, w, crop_bottom)) if (crop_top > 0 or crop_bottom < h) else img
    sw, sh = send_img.size
    if max_dim and max(sw, sh) > max_dim:
        scale = max_dim / float(max(sw, sh))
        new_size = (max(1, int(sw * scale)), max(1, int(sh * scale)))
        resampling = getattr(getattr(Image, "Resampling", Image), "LANCZOS", Image.LANCZOS)
        send_img = send_img.resize(new_size, resampling)
    buf = io.BytesIO()
    send_img.convert("RGB").save(buf, format="JPEG", quality=jpeg_quality, optimize=True)
    return buf.getvalue(), crop_top, crop_bottom, h


def _extract_answers_from_parsed(data, crop_top, crop_bottom, orig_h):
    if isinstance(data, dict):
        if "letter" in data and "answers" not in data:
            answers = [data]
        else:
            answers = data.get("answers")
            if answers is None:
                for val in data.values():
                    if isinstance(val, list):
                        answers = val
                        break
                    if isinstance(val, dict) and "letter" in val:
                        answers = [val]
                        break
    else:
        answers = data

    if not isinstance(answers, list):
        return None

    crop_h = crop_bottom - crop_top
    for ans in answers:
        if (
            isinstance(ans, dict)
            and isinstance(ans.get("box"), list)
            and len(ans["box"]) == 4
        ):
            ymin, xmin, ymax, xmax = [float(v) for v in ans["box"]]
            real_ymin = (ymin / 1000.0 * crop_h + crop_top) / orig_h * 1000.0
            real_ymax = (ymax / 1000.0 * crop_h + crop_top) / orig_h * 1000.0
            ans["box"] = [real_ymin, xmin, real_ymax, xmax]
    return answers


def _record_error_cooldown(
    error_str,
    cooldown,
    cooldown_key,
    label,
    cooldown_seconds,
    overload_cooldown_seconds,
):
    lower = error_str.lower()
    if (
        "401" in error_str
        or "403" in error_str
        or "404" in error_str
        or "PERMISSION_DENIED" in error_str
        or "API_KEY_INVALID" in error_str
        or "not_found" in lower
        or "unavailable for free" in lower
        or "free-models-per-day" in lower
    ):
        cooldown[cooldown_key] = float("inf")
        return f"{label} hết hạn mức ngày/không khả dụng, đã tắt tạm thời"
    if "429" in error_str or "RESOURCE_EXHAUSTED" in error_str or "rate_limit" in lower:
        if isinstance(cooldown_key, tuple) and cooldown_key[0] == "groq":
            wait_s = min(15, cooldown_seconds)
            cooldown[cooldown_key] = time.time() + wait_s
            return f"hết quota phút (429), {label} tạm nghỉ {wait_s}s"
        streak_key = ("streak_429", cooldown_key)
        streak = int(cooldown.get(streak_key, 0)) + 1
        cooldown[streak_key] = streak
        # Exponential backoff when a key/model repeatedly hits 429 (e.g. daily quota exhausted)
        if streak == 1:
            wait_s = cooldown_seconds
        elif streak == 2:
            wait_s = max(cooldown_seconds * 4, 180)
        else:
            wait_s = max(cooldown_seconds * 12, 600)
        cooldown[cooldown_key] = time.time() + wait_s
        return f"hết quota (429), {label} tạm nghỉ {wait_s}s"
    if (
        "502" in error_str
        or "503" in error_str
        or "504" in error_str
        or "UNAVAILABLE" in error_str
        or "DEADLINE_EXCEEDED" in error_str
        or "timeout" in lower
        or "timed out" in lower
    ):
        cooldown[cooldown_key] = time.time() + overload_cooldown_seconds
        if isinstance(cooldown_key, tuple) and cooldown_key[0] == "gemini" and (
            "503" in error_str or "UNAVAILABLE" in error_str
        ):
            # 503 is server-wide per model; skip hammering the same overloaded model on other keys
            cooldown[("gemini_model", cooldown_key[2])] = time.time() + min(
                45, overload_cooldown_seconds
            )
        return f"máy chủ quá tải/timeout, {label} tạm nghỉ {overload_cooldown_seconds}s"
    return error_str[:100]


def _call_openai_compatible(
    provider,
    model,
    jpeg_bytes,
    prompt,
    max_output_tokens,
    request_timeout_ms,
    ocr_text="",
):
    if provider.get("text_only"):
        if not ocr_text:
            raise RuntimeError("không có văn bản OCR cho provider text-only")
        content = (
            f"{prompt}\n\nVĂN BẢN ĐỀ THI ĐÃ QUÉT OCR (hãy trả về JSON chuẩn với 'cau' và 'letter'):\n"
            f"{ocr_text}"
        )
    else:
        b64_img = base64.b64encode(jpeg_bytes).decode("ascii")
        content = [
            {"type": "text", "text": prompt},
            {
                "type": "image_url",
                "image_url": {"url": f"data:image/jpeg;base64,{b64_img}"},
            },
        ]
    payload = {
        "model": model,
        "temperature": 0.0,
        "max_tokens": min(max_output_tokens, 4096 if "gpt-oss" in model else 2500),
        "messages": [
            {
                "role": "user",
                "content": content,
            }
        ],
    }
    if "gpt-oss" not in model:
        payload["response_format"] = {"type": "json_object"}
    headers = {
        "Authorization": f"Bearer {provider['api_key']}",
        "Content-Type": "application/json",
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        ),
    }
    headers.update(provider.get("headers") or {})
    req = urllib.request.Request(
        provider["url"],
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=request_timeout_ms / 1000.0) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        err_body = ""
        try:
            err_body = exc.read().decode("utf-8", errors="ignore")[:180]
        except Exception:
            pass
        raise RuntimeError(f"HTTP {exc.code}: {err_body or exc.reason}") from exc

    choices = body.get("choices") or []
    if not choices:
        raise RuntimeError("Provider không trả về choices")
    msg_obj = choices[0].get("message") or {}
    raw_text = msg_obj.get("content") or msg_obj.get("reasoning") or ""
    usage = (body.get("usage") or {}).get("total_tokens", "?")
    return raw_text, usage


def _run_single_candidate(
    candidate,
    jpeg_bytes,
    prompt,
    crop_top,
    crop_bottom,
    orig_h,
    cooldown,
    cooldown_lock,
    cooldown_seconds,
    overload_cooldown_seconds,
    request_timeout_ms,
    thinking_budget,
    max_output_tokens,
    ocr_text="",
):
    kind = candidate[0]
    if kind == "gemini":
        _, key_label, g_client, model = candidate
        cd_key = ("gemini", key_label, model)
        try:
            print(f"-> Đang gửi ảnh lên {model} [{key_label}]...")
            cfg_kwargs = dict(
                temperature=0.0,
                response_mime_type="application/json",
                response_schema=RESPONSE_SCHEMA,
                max_output_tokens=max_output_tokens,
                http_options=types.HttpOptions(timeout=request_timeout_ms),
            )
            if thinking_budget > 0:
                eff_budget = min(max(thinking_budget, 1536), 2048) if "lite" in model else thinking_budget
                cfg_kwargs["thinking_config"] = types.ThinkingConfig(
                    thinking_budget=eff_budget
                )

            image_part = types.Part.from_bytes(data=jpeg_bytes, mime_type="image/jpeg")
            response = g_client.models.generate_content(
                model=model,
                contents=[image_part, prompt],
                config=types.GenerateContentConfig(**cfg_kwargs),
            )
            raw_text = response.text or ""
            data = parse_json(raw_text)
            answers = _extract_answers_from_parsed(data, crop_top, crop_bottom, orig_h)
            if answers is not None:
                with cooldown_lock:
                    cooldown.pop(("streak_429", cd_key), None)
                usage = (
                    response.usage_metadata.total_token_count
                    if response.usage_metadata
                    else "?"
                )
                print(f"[{model} | {key_label}] {usage} token | tìm thấy {len(answers)} câu")
                return answers, None

            print(f"[{model} | {key_label}] JSON lạ: {raw_text[:200]}")
            return None, "model không trả về danh sách đáp án hợp lệ"
        except Exception as exc:
            error = str(exc)
            print(f"[{model} | {key_label}] lỗi: {error[:150]}")
            with cooldown_lock:
                err_msg = _record_error_cooldown(
                    error,
                    cooldown,
                    cd_key,
                    f"{model}/{key_label}",
                    cooldown_seconds,
                    overload_cooldown_seconds,
                )
            return None, err_msg

    # OpenAI-compatible fallback provider
    _, provider, model = candidate
    p_name = provider["name"]
    cd_key = (p_name, "default", model)
    try:
        print(f"-> Dự phòng [{p_name}] {model}...")
        raw_text, usage = _call_openai_compatible(
            provider,
            model,
            jpeg_bytes,
            prompt,
            max_output_tokens,
            request_timeout_ms,
            ocr_text=ocr_text,
        )
        data = parse_json(raw_text)
        answers = _extract_answers_from_parsed(data, crop_top, crop_bottom, orig_h)
        if answers is not None and (answers or not provider.get("text_only")):
            with cooldown_lock:
                cooldown.pop(("streak_429", cd_key), None)
            print(f"[{p_name} | {model}] {usage} token | tìm thấy {len(answers)} câu")
            return answers, None
        if answers == [] and provider.get("text_only"):
            return None, f"{p_name}/{model} không trích xuất được đáp án từ OCR"
        print(f"[{p_name} | {model}] JSON lạ: {raw_text[:200]}")
        return None, "provider dự phòng không trả về JSON hợp lệ"
    except Exception as exc:
        error = str(exc)
        print(f"[{p_name} | {model}] lỗi: {error[:150]}")
        with cooldown_lock:
            err_msg = _record_error_cooldown(
                error,
                cooldown,
                cd_key,
                f"{p_name}/{model}",
                cooldown_seconds,
                overload_cooldown_seconds,
            )
        return None, err_msg


def ask_model(
    client,
    img,
    models,
    cooldown,
    cooldown_seconds=45,
    overload_cooldown_seconds=20,
    request_timeout_ms=10000,
    thinking_budget=1024,
    max_output_tokens=16384,
    crop_margins=True,
    subject=None,
    fallback_providers=None,
    cancel_event=None,
    max_parallel=2,
    ocr_text_fn=None,
):
    """Query Gemini & fallback providers in parallel waves (first valid response wins)."""
    prompt = build_prompt(subject) if subject is not None else PROMPT
    jpeg_bytes, crop_top, crop_bottom, orig_h = prepare_send_image(
        img, crop_margins=crop_margins
    )

    if isinstance(client, (list, tuple)):
        gemini_clients = list(client)
    elif client is not None:
        gemini_clients = [("key#1", client)]
    else:
        gemini_clients = []

    fallback_list = list(fallback_providers or [])
    cooldown_lock = threading.Lock()
    now = time.time()

    worker_limit = max(1, int(max_parallel))

    # Build ordered candidate list in two tiers so fast '-lite' models NEVER steal turns
    # from stronger reasoning models during parallel racing:
    # - Tier 1: non-lite Gemini models (with diagonal pairing across keys when parallel)
    # - Tier 2: lite Gemini models + OpenAI-compatible fallback providers (OpenRouter, Groq)
    candidates = []
    if gemini_clients:
        n_keys = len(gemini_clients)
        primary_models = [m for m in models if "lite" not in m]
        lite_models = [m for m in models if "lite" in m]

        for group in (primary_models, lite_models):
            if not group:
                continue
            seen_pairs = set()
            if worker_limit > 1:
                for idx in range(max(n_keys, len(group))):
                    m = group[idx % len(group)]
                    k_label, g_client = gemini_clients[idx % n_keys]
                    if (k_label, m) not in seen_pairs:
                        seen_pairs.add((k_label, m))
                        candidates.append(("gemini", k_label, g_client, m))
            for m in group:
                for k_label, g_client in gemini_clients:
                    if (k_label, m) not in seen_pairs:
                        seen_pairs.add((k_label, m))
                        candidates.append(("gemini", k_label, g_client, m))

    # 2. OpenAI-compatible fallback providers (always Tier 2)
    for provider in fallback_list:
        for m in provider["models"]:
            candidates.append(("oai", provider, m))

    last_error = "không có model hoặc API khả dụng"
    max_total_seconds = max(34.0, (request_timeout_ms / 1000.0) * 3.0)
    start_ts = time.time()

    def _cand_ready_at(cand):
        if cand[0] == "gemini":
            return max(
                cooldown.get(("gemini", cand[1], cand[3]), 0),
                cooldown.get(("gemini_model", cand[3]), 0),
            )
        return cooldown.get((cand[1]["name"], "default", cand[2]), 0)

    def _collect_active(ts_now):
        return [c for c in candidates if _cand_ready_at(c) <= ts_now]

    def _min_candidate_wait(ts_now):
        waits = [
            _cand_ready_at(c) - ts_now
            for c in candidates
            if _cand_ready_at(c) != float("inf") and _cand_ready_at(c) > ts_now
        ]
        return min(waits) if waits else None

    for attempt_pass in range(2):
        remaining = _collect_active(time.time())
        if not remaining:
            now_ts = time.time()
            min_wait = _min_candidate_wait(now_ts)
            if min_wait is None:
                return None, "tất cả API key đều bị từ chối hoặc chưa cấu hình"
            wait_s = max(0.5, min_wait + 0.05)
            if wait_s > 22.0 or (now_ts - start_ts + wait_s) > max_total_seconds:
                return None, f"tất cả model/API đang tạm nghỉ (thử lại sau {int(wait_s)}s)"
            deadline = now_ts + wait_s
            while time.time() < deadline:
                if cancel_event is not None and cancel_event.is_set():
                    return None, "đã hủy lượt"
                time.sleep(min(0.25, max(0.05, deadline - time.time())))
            remaining = _collect_active(time.time())
            if not remaining:
                return None, f"tất cả model/API đang tạm nghỉ (thử lại sau {int(wait_s)}s)"

        while remaining:
            if cancel_event is not None and cancel_event.is_set():
                return None, "đã hủy lượt"
            if time.time() - start_ts > max_total_seconds:
                break

            # Pick up to worker_limit candidates using distinct (provider, key_label) per wave,
            # and never mix Tier 1 (strong Gemini) with Tier 2 (lite / fallback) in the same wave.
            wave = []
            used_buckets = set()
            next_remaining = []
            first_is_tier1 = remaining[0][0] == "gemini" and "lite" not in remaining[0][3]
            for cand in remaining:
                cand_is_tier1 = cand[0] == "gemini" and "lite" not in cand[3]
                if cand_is_tier1 != first_is_tier1:
                    next_remaining.append(cand)
                    continue
                bucket = ("gemini", cand[1]) if cand[0] == "gemini" else (cand[1]["name"], "default")
                if len(wave) < worker_limit and bucket not in used_buckets:
                    wave.append(cand)
                    used_buckets.add(bucket)
                else:
                    next_remaining.append(cand)
            # Keep Tier 1 (strong Gemini) to at most 1 parallel wave when Tier 2 exists,
            # so a Gemini outage fails over to OpenRouter/Groq/lite in ~10s instead of looping.
            if first_is_tier1 and worker_limit > 1:
                has_tier2 = any(
                    not (c[0] == "gemini" and "lite" not in c[3]) for c in next_remaining
                )
                if has_tier2:
                    next_remaining = [
                        c for c in next_remaining if not (c[0] == "gemini" and "lite" not in c[3])
                    ]
            remaining = next_remaining

            if len(wave) == 1:
                cand_ocr = (
                    ocr_text_fn()
                    if (wave[0][0] == "oai" and wave[0][1].get("text_only") and ocr_text_fn)
                    else ""
                )
                answers, err = _run_single_candidate(
                    wave[0],
                    jpeg_bytes,
                    prompt,
                    crop_top,
                    crop_bottom,
                    orig_h,
                    cooldown,
                    cooldown_lock,
                    cooldown_seconds,
                    overload_cooldown_seconds,
                    request_timeout_ms,
                    thinking_budget,
                    max_output_tokens,
                    ocr_text=cand_ocr,
                )
                if answers is not None:
                    return answers, None
                last_error = err or last_error
                continue

            needs_ocr = any(
                c[0] == "oai" and c[1].get("text_only") for c in wave
            )
            wave_ocr_text = ocr_text_fn() if (needs_ocr and ocr_text_fn) else ""

            executor = concurrent.futures.ThreadPoolExecutor(max_workers=len(wave))
            try:
                futures = [
                    executor.submit(
                        _run_single_candidate,
                        cand,
                        jpeg_bytes,
                        prompt,
                        crop_top,
                        crop_bottom,
                        orig_h,
                        cooldown,
                        cooldown_lock,
                        cooldown_seconds,
                        overload_cooldown_seconds,
                        request_timeout_ms,
                        thinking_budget,
                        max_output_tokens,
                        wave_ocr_text if (cand[0] == "oai" and cand[1].get("text_only")) else "",
                    )
                    for cand in wave
                ]
                wave_timeout = (request_timeout_ms / 1000.0) + 2.0
                try:
                    for fut in concurrent.futures.as_completed(futures, timeout=wave_timeout):
                        if cancel_event is not None and cancel_event.is_set():
                            return None, "đã hủy lượt"
                        answers, err = fut.result()
                        if answers is not None:
                            return answers, None
                        if err:
                            last_error = err
                except concurrent.futures.TimeoutError:
                    last_error = f"đợt gọi quá {wave_timeout:.0f}s"
            finally:
                executor.shutdown(wait=False, cancel_futures=True)

        if attempt_pass == 0 and (time.time() - start_ts) < 20.0:
            min_wait = _min_candidate_wait(time.time())
            if min_wait is not None and min_wait <= 18.0:
                continue
        break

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
        api_keys=None,
        models=DEFAULT_GEMINI_MODELS,
        hotkey_solve="ctrl+shift+space",
        hotkey_solve_alt="f8",
        hotkey_clear="f9",
        enable_hotkeys=True,
        use_middle_click=True,
        auto_hide_seconds=5.0,
        debounce_seconds=0.8,
        cooldown_seconds=45,
        overload_cooldown_seconds=20,
        request_timeout_ms=10000,
        ocr_langs=("vi", "en-US"),
        dot_color=(212, 212, 212),
        dot_size=6,
        status_size=6,
        processing_timeout_seconds=120,
        thinking_budget=1024,
        max_output_tokens=16384,
        crop_margins=True,
        subject=None,
        openrouter_key=None,
        groq_key=None,
        max_parallel=2,
    ):
        raw_keys = api_keys if api_keys is not None else os.environ.get("GEMINI_API_KEYS", "")
        parsed_keys = parse_api_keys(raw_keys)
        single_key = (api_key if api_key is not None else os.environ.get("GEMINI_API_KEY", "")).strip()
        if single_key and single_key not in parsed_keys:
            parsed_keys.insert(0, single_key)

        self.api_keys = parsed_keys
        self.api_key = parsed_keys[0] if parsed_keys else ""
        self.clients = [(f"key#{i + 1}", genai.Client(api_key=k)) for i, k in enumerate(parsed_keys)]
        self.client = self.clients[0][1] if self.clients else None
        self.fallback_providers = build_fallback_providers(
            openrouter_key=openrouter_key,
            groq_key=groq_key,
        )
        self.models = list(models)
        self.hotkey_solve = hotkey_solve
        self.hotkey_solve_alt = hotkey_solve_alt
        self.hotkey_clear = hotkey_clear
        self.enable_hotkeys = enable_hotkeys
        self.use_middle_click = use_middle_click
        self.auto_hide_seconds = auto_hide_seconds
        self.debounce_seconds = debounce_seconds
        self.cooldown_seconds = cooldown_seconds
        self.overload_cooldown_seconds = overload_cooldown_seconds
        self.request_timeout_ms = request_timeout_ms
        self.ocr_langs = list(ocr_langs)
        self.processing_timeout_seconds = processing_timeout_seconds
        self.thinking_budget = thinking_budget
        self.max_output_tokens = max_output_tokens
        self.crop_margins = crop_margins
        self.subject = subject if subject is not None else (DEFAULT_SUBJECT or None)
        self.max_parallel = max_parallel
        self.cooldown = {}

        self.overlay = NativeOverlay(
            dot_color=dot_color, dot_size=dot_size, status_size=status_size
        )
        self.busy = False
        self.lock = threading.Lock()
        self.watchdog_timer = None
        self.generation = 0
        self.last_trigger_time = 0.0
        self._cancel_event = threading.Event()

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
                self.busy = False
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
            self._cancel_event.set()
        self._cancel_watchdog()
        self.overlay.clear()
        self.overlay.set_status("idle")

    def trigger_solve(self):
        now = time.time()
        with self.lock:
            if now - self.last_trigger_time < self.debounce_seconds:
                return
            if self.busy:
                elapsed = now - self.last_trigger_time
                if elapsed < 2.5:
                    print(f"⏳ Đang xử lý lượt #{self.generation}, bỏ qua click chồng lượt.")
                    return
                print(f"🔄 Hủy lượt cũ #{self.generation} ({elapsed:.1f}s), chuyển sang câu mới.")
                self._cancel_event.set()
            self.last_trigger_time = now
            self.generation += 1
            generation = self.generation
            self.busy = True
            self._cancel_event = threading.Event()
            cancel_event = self._cancel_event

        self._cancel_watchdog()
        print(f"\n========== BẮT ĐẦU LƯỢT MỚI #{generation} ==========")
        self.overlay.clear()
        self.overlay.set_status("busy")
        self.watchdog_timer = threading.Timer(
            self.processing_timeout_seconds, self._watchdog_expired, args=(generation,)
        )
        self.watchdog_timer.daemon = True
        self.watchdog_timer.start()
        threading.Thread(
            target=self._worker, args=(generation, cancel_event), daemon=True
        ).start()

    def _worker(self, generation, cancel_event=None):
        try:
            self.overlay.hide_temporarily(wait=True)
            img = capture_screen()
            self.overlay.restore_visibility()

            if not self._is_current(generation):
                return

            width, height = img.size
            ocr_box = {"words": None}

            def _run_ocr():
                ocr_box["words"] = ocr_words(img, self.ocr_langs)

            ocr_thread = threading.Thread(target=_run_ocr, daemon=True)
            ocr_thread.start()

            def _get_ocr_text():
                ocr_thread.join(timeout=8.0)
                w_list = ocr_box["words"] or []
                if not w_list:
                    return ""
                limit_x = _detect_content_limit_x(w_list, width)
                filtered = [w for w in w_list if float(w.get("x", 0)) < limit_x]
                rows = _cluster_rows(filtered or w_list)
                return "\n".join(
                    " ".join(str(w.get("text", "")) for w in row) for row in rows
                ).strip()

            answers, error = ask_model(
                self.clients,
                img,
                models=self.models,
                cooldown=self.cooldown,
                cooldown_seconds=self.cooldown_seconds,
                overload_cooldown_seconds=self.overload_cooldown_seconds,
                request_timeout_ms=self.request_timeout_ms,
                thinking_budget=self.thinking_budget,
                max_output_tokens=self.max_output_tokens,
                crop_margins=self.crop_margins,
                subject=self.subject,
                fallback_providers=self.fallback_providers,
                cancel_event=cancel_event,
                max_parallel=self.max_parallel,
                ocr_text_fn=_get_ocr_text,
            )
            if not self._is_current(generation):
                print(f"-> Bỏ kết quả của lượt cũ #{generation}; đã có ảnh mới.")
                return

            ocr_thread.join(timeout=10.0)
            if not self._is_current(generation):
                return
            words = ocr_box["words"]
            index = build_option_index_from_words(words, width) if words else {}
            if answers is None:
                print(f"✖ Lỗi: {error}")
                self.overlay.set_status("err")
                return
            if not answers:
                print("⚠ Không tìm thấy câu hỏi trắc nghiệm trên màn hình.")
                self.overlay.set_status("err")
                return

            labels = []
            for answer in answers:
                if not self._is_current(generation):
                    return
                if not isinstance(answer, dict):
                    continue
                letter = str(answer.get("letter", "")).strip().upper()[:1]
                if letter not in ("A", "B", "C", "D"):
                    continue
                q_raw = answer.get("cau", "?")
                q_match = re.search(r"\d+", str(q_raw))
                q_label = q_match.group() if q_match else str(q_raw)
                labels.append(letter if len(answers) == 1 else f"{q_label}:{letter}")
                reason = str(answer.get("analysis", ""))[:90]
                print(f"-> Câu {q_label}: {letter} | {reason}")

            if not self._is_current(generation):
                return
            self.overlay.mark([], 0.0)
            if labels:
                ans_text = " ".join(labels)
                self.overlay.set_status_text(
                    ans_text, auto_hide_seconds=self.auto_hide_seconds
                )
                self.overlay.set_status("ok")
                print(f"✔ Lượt #{generation}: đáp án -> {ans_text}")
            else:
                self.overlay.set_status_text("", 0.0)
                self.overlay.set_status("err")
                print("⚠ Không trích xuất được đáp án hợp lệ.")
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
        if not self.clients and not self.fallback_providers:
            raise SystemExit(
                "Chưa đặt GEMINI_API_KEY / GEMINI_API_KEYS hoặc OPENROUTER_API_KEY / GROQ_API_KEY."
            )
        if self.enable_hotkeys:
            keyboard.add_hotkey(self.hotkey_solve, self.trigger_solve)
            keyboard.add_hotkey(self.hotkey_solve_alt, self.trigger_solve)
            keyboard.add_hotkey(self.hotkey_clear, self.clear)
        if self.use_middle_click:
            threading.Thread(target=self.mouse_loop, daemon=True).start()
        fallback_names = [p["name"] for p in self.fallback_providers]
        print(
            f"Ứng dụng đã sẵn sàng | Gemini keys: {len(self.clients)} | "
            f"Dự phòng: {fallback_names or ['không']}"
        )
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
