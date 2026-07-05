import os
import re
import time
from html import escape
from flask import Flask, request, send_from_directory, jsonify, url_for
from werkzeug.utils import secure_filename

app = Flask(__name__)

# =========================
# 基本配置
# =========================
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_ROOT_DIR = os.path.join(BASE_DIR, "received_files")

# 四类上传目录
VIOLATION_DIR = os.path.join(UPLOAD_ROOT_DIR, "violation")     # 违规行为
DANGER_DIR = os.path.join(UPLOAD_ROOT_DIR, "danger")           # 危险行为
VIDEO_DIR = os.path.join(UPLOAD_ROOT_DIR, "videos")            # 录制视频
SCREENSHOT_DIR = os.path.join(UPLOAD_ROOT_DIR, "screenshots")  # 重要截图
OTHER_DIR = os.path.join(UPLOAD_ROOT_DIR, "others")

for d in [VIOLATION_DIR, DANGER_DIR, VIDEO_DIR, SCREENSHOT_DIR, OTHER_DIR]:
    os.makedirs(d, exist_ok=True)

UPLOAD_TOKEN = "smartcamera123"

# 最大上传文件大小：1GB
app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024 * 1024

IMAGE_EXTS = [".jpg", ".jpeg", ".png", ".bmp", ".webp"]
VIDEO_EXTS = [".mp4", ".avi", ".mov", ".mkv"]


# =========================
# 分类配置
# =========================
CATEGORY_INFO = {
    "violation": {
        "title": "违规行为上传区",
        "dir": VIOLATION_DIR,
    },
    "danger": {
        "title": "危险行为上传区",
        "dir": DANGER_DIR,
    },
    "video": {
        "title": "录制视频上传区",
        "dir": VIDEO_DIR,
    },
    "screenshot": {
        "title": "重要截图上传区",
        "dir": SCREENSHOT_DIR,
    },
    "other": {
        "title": "其他文件",
        "dir": OTHER_DIR,
    }
}


# =========================
# 文件类型判断
# =========================
def get_file_kind(filename):
    ext = os.path.splitext(filename)[1].lower()

    if ext in IMAGE_EXTS:
        return "image"
    elif ext in VIDEO_EXTS:
        return "video"
    else:
        return "other"


def format_file_size(size_bytes):
    if size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} KB"
    return f"{size_bytes / 1024 / 1024:.2f} MB"


# =========================
# 根据上传参数或文件名判断分类
# =========================
def get_category(filename):
    """
    上传时可以通过表单字段 category 或 file_type 指定分类：
    category: violation / danger / video / screenshot
    file_type: alarm / violation / danger / video / picture / screenshot

    如果没有传参数，则根据文件名自动判断：
    violation_xxx.jpg  -> 违规行为上传区
    danger_xxx.jpg     -> 危险行为上传区
    video_xxx.mp4      -> 录制视频上传区
    picture_xxx.jpg    -> 重要截图上传区
    """
    category = request.form.get("category", "").strip().lower()
    file_type = request.form.get("file_type", "").strip().lower()

    # 优先使用边缘端上传时传来的 file_type
    if file_type == "violation":
        return "violation"
    elif file_type == "danger":
        return "danger"
    elif file_type == "video":
        return "video"
    elif file_type == "picture":
        return "screenshot"

    # 兼容原来的 category 字段
    if category in ["violation", "danger", "video", "screenshot"]:
        return category

    name = filename.lower()
    file_kind = get_file_kind(filename)

    if name.startswith("violation") or "violation" in name or "违规" in name:
        return "violation"

    if name.startswith("danger") or "danger" in name or "危险" in name or "fire" in name or "smoke" in name:
        return "danger"

    if name.startswith("video") or name.startswith("record") or "record" in name or file_kind == "video":
        return "video"

    if name.startswith("capture") or name.startswith("picture") or name.startswith("screenshot") or "截图" in name:
        return "screenshot"

    return "other"


# =========================
# 文件列表
# =========================
def get_file_list(category):
    file_dir = CATEGORY_INFO[category]["dir"]
    files = []

    for name in os.listdir(file_dir):
        file_path = os.path.join(file_dir, name)

        if not os.path.isfile(file_path):
            continue

        files.append({
            "name": name,
            "category": category,
            "kind": get_file_kind(name),
            "mtime": os.path.getmtime(file_path),
            "size": os.path.getsize(file_path)
        })

    files.sort(key=lambda x: x["mtime"], reverse=True)
    return files


# =========================
# 标签解析
# =========================
def normalize_key(text):
    return re.sub(r"[^a-z0-9]", "", text.lower())


def extract_name_tokens(filename, prefix):
    """
    从规范文件名中提取类型字段。
    例如：violation_NoMask_NoGloves_20260630_210530.jpg
    返回：["NoMask", "NoGloves"]
    """
    base = os.path.splitext(filename)[0]
    prefix_text = prefix + "_"

    if not base.lower().startswith(prefix_text):
        return []

    content = base[len(prefix_text):]
    parts = [p for p in content.split("_") if p]

    # 去掉结尾时间字段，例如 20260630、210530，以及重复文件名追加的时间戳
    while parts and parts[-1].isdigit():
        parts.pop()

    return parts


VIOLATION_LABEL_MAP = {
    "nomask": "未佩戴口罩",
    "nogloves": "未佩戴手套",
    "noheadmask": "未佩戴头套",
    "nolabcoat": "未穿实验服",
    "nogoogles": "未佩戴护目镜",
    "nogoggles": "未佩戴护目镜",
    "drinking": "饮水",
    "eating": "进食",
}

# 用于非规范旧文件名的兜底识别，长词放前面，避免 NoHeadMask 被 mask 抢先匹配
VIOLATION_FALLBACK_KEYS = [
    "noheadmask",
    "nolabcoat",
    "nogoogles",
    "nogoggles",
    "nogloves",
    "nomask",
    "drinking",
    "eating",
]


DANGER_LABEL_MAP = {
    "fire": "明火检测",
    "flame": "明火检测",
    "smoke": "烟雾检测",
    "gas": "气体泄漏报警",
    "abnormal": "异常储存",
    "operation": "操作不规范",
}

DANGER_FALLBACK_KEYS = [
    "flame",
    "fire",
    "smoke",
    "gas",
    "abnormal",
    "operation",
]


def get_violation_tag(filename):
    labels = []

    for token in extract_name_tokens(filename, "violation"):
        key = normalize_key(token)
        if key in VIOLATION_LABEL_MAP and VIOLATION_LABEL_MAP[key] not in labels:
            labels.append(VIOLATION_LABEL_MAP[key])

    if labels:
        return "、".join(labels)

    # 兜底：兼容旧文件名或手动上传文件名
    normalized_name = normalize_key(os.path.splitext(filename)[0])
    for key in VIOLATION_FALLBACK_KEYS:
        if key in normalized_name and VIOLATION_LABEL_MAP[key] not in labels:
            labels.append(VIOLATION_LABEL_MAP[key])

    return "、".join(labels) if labels else "违规行为"


def get_danger_tag(filename):
    labels = []

    for token in extract_name_tokens(filename, "danger"):
        key = normalize_key(token)
        if key in DANGER_LABEL_MAP and DANGER_LABEL_MAP[key] not in labels:
            labels.append(DANGER_LABEL_MAP[key])

    if labels:
        return "、".join(labels)

    normalized_name = normalize_key(os.path.splitext(filename)[0])
    for key in DANGER_FALLBACK_KEYS:
        if key in normalized_name and DANGER_LABEL_MAP[key] not in labels:
            labels.append(DANGER_LABEL_MAP[key])

    return "、".join(labels) if labels else "危险行为"


def get_card_tag(category, filename):
    if category == "violation":
        return get_violation_tag(filename)
    if category == "danger":
        return get_danger_tag(filename)
    return ""


# =========================
# 首页
# =========================
@app.route("/")
def index():
    violation_files = get_file_list("violation")
    danger_files = get_file_list("danger")
    video_files = get_file_list("video")
    screenshot_files = get_file_list("screenshot")

    total_count = (
        len(violation_files)
        + len(danger_files)
        + len(video_files)
        + len(screenshot_files)
    )

    html = f"""
<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>SmartCamera 云端远程监测中心</title>
<meta http-equiv="refresh" content="5">
<style>
    * {{
        box-sizing: border-box;
    }}

    body {{
        margin: 0;
        padding: 0;
        background: #f3f6fb;
        font-family: Arial, "Microsoft YaHei", sans-serif;
        color: #0f172a;
    }}

    .page {{
        width: 1360px;
        min-height: 100vh;
        margin: 0 auto;
        padding: 20px 22px 28px;
        background: linear-gradient(180deg, #f8fafc 0%, #eef3f8 100%);
    }}

    .header {{
        display: flex;
        align-items: flex-start;
        justify-content: space-between;
        margin-bottom: 16px;
    }}

    .title h1 {{
        margin: 0 0 7px;
        font-size: 30px;
        line-height: 1.2;
        letter-spacing: 0.5px;
        color: #0f172a;
    }}

    .title p {{
        margin: 0;
        color: #64748b;
        font-size: 14px;
    }}

    .summary {{
        display: flex;
        align-items: center;
        gap: 14px;
        padding-top: 6px;
    }}

    .refresh-btn {{
        padding: 10px 22px;
        border: none;
        border-radius: 7px;
        background: #2563eb;
        color: white;
        font-size: 14px;
        font-weight: 700;
        cursor: pointer;
        box-shadow: 0 7px 16px rgba(37, 99, 235, 0.28);
    }}

    .refresh-btn:hover {{
        background: #1d4ed8;
    }}

    .stat {{
        font-size: 13px;
        color: #52637a;
        white-space: nowrap;
    }}

    .stat b {{
        color: #2563eb;
        font-size: 17px;
        padding: 0 4px;
    }}

    .section {{
        background: rgba(255, 255, 255, 0.92);
        border: 1px solid #e2e8f0;
        border-radius: 14px;
        padding: 13px 14px 18px;
        margin-bottom: 18px;
        box-shadow: 0 4px 16px rgba(15, 23, 42, 0.07);
    }}

    .section-title {{
        display: flex;
        align-items: center;
        gap: 10px;
        margin: 0 0 12px;
        font-size: 22px;
        line-height: 1.2;
        color: #111827;
    }}

    .section-title::before {{
        content: "";
        width: 5px;
        height: 26px;
        border-radius: 4px;
        background: #2563eb;
        display: inline-block;
    }}

    .grid {{
        display: grid;
        grid-template-columns: repeat(4, minmax(0, 1fr));
        gap: 14px;
    }}

    .card {{
        display: grid;
        grid-template-columns: 168px 1fr;
        min-height: 136px;
        background: #ffffff;
        border: 1px solid #e5e7eb;
        border-radius: 10px;
        overflow: hidden;
        box-shadow: 0 2px 9px rgba(15, 23, 42, 0.09);
    }}

    .card.video-card {{
        display: block;
    }}

    .thumb {{
        position: relative;
        height: 136px;
        background: #111827;
        overflow: hidden;
    }}

    .thumb img {{
        width: 100%;
        height: 100%;
        object-fit: cover;
        display: block;
    }}

    .thumb video {{
        width: 100%;
        height: 126px;
        background: #111827;
        display: block;
    }}

    .video-card .thumb {{
        height: 126px;
        border-bottom: 1px solid #e5e7eb;
    }}

    .placeholder {{
        width: 100%;
        height: 100%;
        background: linear-gradient(135deg, #dbeafe, #f8fafc 48%, #dcfce7);
        position: relative;
    }}

    .placeholder::after {{
        content: "等待上传";
        position: absolute;
        left: 50%;
        top: 50%;
        transform: translate(-50%, -50%);
        color: #64748b;
        font-size: 16px;
        font-weight: 700;
        border: 2px dashed #93c5fd;
        padding: 12px 18px;
        border-radius: 8px;
        background: rgba(255,255,255,0.68);
    }}

    .tag {{
        position: absolute;
        left: 8px;
        bottom: 8px;
        z-index: 2;
        max-width: calc(100% - 16px);
        padding: 5px 9px;
        background: #dc2626;
        color: white;
        font-weight: 800;
        font-size: 14px;
        line-height: 1.2;
        border-radius: 4px;
        box-shadow: 0 2px 7px rgba(0,0,0,0.25);
    }}

    .info {{
        padding: 12px 12px 8px;
        font-size: 13px;
        overflow: hidden;
    }}

    .name {{
        min-height: 38px;
        font-weight: 800;
        color: #0f172a;
        margin-bottom: 8px;
        word-break: break-all;
    }}

    .meta {{
        margin: 6px 0;
        color: #64748b;
    }}

    .download-link {{
        margin-top: 5px;
        color: #2563eb;
        font-weight: 700;
        text-decoration: none;
        display: inline-block;
        font-size: 13px;
    }}

    .download-link:hover {{
        text-decoration: underline;
    }}

    .empty-grid {{
        display: grid;
        grid-template-columns: repeat(4, 1fr);
        gap: 14px;
    }}

    .empty-card {{
        height: 136px;
        background: #ffffff;
        border: 1px dashed #cbd5e1;
        border-radius: 10px;
        display: flex;
        align-items: center;
        justify-content: center;
        color: #94a3b8;
        font-weight: 700;
    }}

    @media (max-width: 1200px) {{
        .page {{
            width: 100%;
        }}
        .header {{
            align-items: flex-start;
            flex-direction: column;
            gap: 14px;
        }}
        .summary {{
            flex-wrap: wrap;
        }}
        .grid,
        .empty-grid {{
            grid-template-columns: repeat(2, 1fr);
        }}
    }}

    @media (max-width: 720px) {{
        .grid,
        .empty-grid {{
            grid-template-columns: 1fr;
        }}
        .card {{
            grid-template-columns: 150px 1fr;
        }}
    }}
</style>
</head>
<body>
<div class="page">
    <div class="header">
        <div class="title">
            <h1>SmartCamera 云端远程监测中心</h1>
            <p>边缘端上传的异常信息、录像和截图将在此分类展示。</p>
        </div>
        <div class="summary">
            <button class="refresh-btn" onclick="location.reload()">⟳ 刷新页面</button>
            <div class="stat">自动刷新：<b>5</b>秒</div>
            <div class="stat">文件总数：<b>{total_count}</b></div>
            <div class="stat">违规行为：<b>{len(violation_files)}</b></div>
            <div class="stat">危险行为：<b>{len(danger_files)}</b></div>
            <div class="stat">录制视频：<b>{len(video_files)}</b></div>
            <div class="stat">重要截图：<b>{len(screenshot_files)}</b></div>
        </div>
    </div>
"""

    html += build_section_html("violation", violation_files)
    html += build_section_html("danger", danger_files)
    html += build_section_html("video", video_files)
    html += build_section_html("screenshot", screenshot_files)

    html += """
</div>
</body>
</html>
"""
    return html


# =========================
# 生成分类区域HTML
# =========================
def build_section_html(category, files):
    info = CATEGORY_INFO[category]
    html = f"""
    <section class="section">
        <h2 class="section-title">{info["title"]}</h2>
    """

    if not files:
        html += """
        <div class="empty-grid">
            <div class="empty-card">暂无上传文件</div>
            <div class="empty-card">暂无上传文件</div>
            <div class="empty-card">暂无上传文件</div>
            <div class="empty-card">暂无上传文件</div>
        </div>
        </section>
        """
        return html

    html += '<div class="grid">'

    for item in files:
        name = item["name"]
        kind = item["kind"]
        safe_name = escape(name)

        file_url = url_for(
            "get_file",
            category=category,
            filename=name
        )

        file_size_text = format_file_size(item["size"])
        time_text = time.strftime(
            "%Y-%m-%d %H:%M:%S",
            time.localtime(item["mtime"])
        )

        tag_text = get_card_tag(category, name)
        tag_html = f'<div class="tag">{escape(tag_text)}</div>' if tag_text else ""

        card_class = "card video-card" if kind == "video" else "card"
        html += f'<div class="{card_class}">'

        if kind == "image":
            html += f"""
            <div class="thumb">
                <img src="{file_url}" alt="{safe_name}">
                {tag_html}
            </div>
            """

        elif kind == "video":
            html += f"""
            <div class="thumb">
                <video src="{file_url}" controls preload="metadata"></video>
            </div>
            """

        else:
            html += """
            <div class="thumb">
                <div class="placeholder"></div>
            </div>
            """

        html += f"""
            <div class="info">
                <div class="name">{safe_name}</div>
                <div class="meta">大小：{file_size_text}</div>
                <div class="meta">上传时间：{time_text}</div>
                <a href="{file_url}" class="download-link" download>↓ 下载文件</a>
            </div>
        """

        html += '</div>'

    html += '</div></section>'
    return html


# =========================
# 上传接口：ELF2/RK3588通过POST上传文件
# =========================
@app.route("/upload", methods=["POST"])
def upload_file():
    token = request.form.get("token", "")

    if token != UPLOAD_TOKEN:
        return jsonify({
            "success": False,
            "message": "上传密钥错误"
        }), 403

    if "file" not in request.files:
        return jsonify({
            "success": False,
            "message": "没有收到文件"
        }), 400

    file = request.files["file"]

    if file.filename == "":
        return jsonify({
            "success": False,
            "message": "文件名为空"
        }), 400

    filename = secure_filename(file.filename)

    if filename == "":
        filename = f"upload_{int(time.time())}.bin"

    category = get_category(filename)

    # 视频文件强制进入录制视频区，避免误分类
    if get_file_kind(filename) == "video":
        category = "video"

    save_dir = CATEGORY_INFO[category]["dir"]
    save_path = os.path.join(save_dir, filename)

    # 如果文件名重复，自动加时间戳，避免覆盖
    if os.path.exists(save_path):
        name, ext = os.path.splitext(filename)
        filename = f"{name}_{int(time.time())}{ext}"
        save_path = os.path.join(save_dir, filename)

    try:
        file.save(save_path)

        return jsonify({
            "success": True,
            "message": "文件接收成功",
            "filename": filename,
            "category": category,
            "file_kind": get_file_kind(filename)
        })

    except Exception as e:
        return jsonify({
            "success": False,
            "message": f"文件保存失败：{e}"
        }), 500


# =========================
# 文件访问接口
# /files/violation/xxx.jpg
# /files/danger/xxx.jpg
# /files/video/xxx.mp4
# /files/screenshot/xxx.png
# =========================
@app.route("/files/<category>/<path:filename>")
def get_file(category, filename):
    if category not in CATEGORY_INFO:
        return "文件类型错误", 400

    file_dir = CATEGORY_INFO[category]["dir"]
    return send_from_directory(file_dir, filename)


# =========================
# 网站图标，避免 favicon.ico 的 404 打印
# =========================
@app.route("/favicon.ico")
def favicon():
    return "", 204


# =========================
# 程序入口
# =========================
if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=8000,
        debug=False
    )
