import os

# 项目根目录
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 资源路径
RESOURCES_DIR = os.path.join(PROJECT_ROOT, "resources")
FONTS_DIR = os.path.join(RESOURCES_DIR, "fonts")
UI_DIR = os.path.join(RESOURCES_DIR, "ui")

# 字体路径（按优先级排列）
FONT_CANDIDATES = [
    os.path.join(FONTS_DIR, "NotoSansSC-VF.ttf"),
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/simhei.ttf",
    "C:/Windows/Fonts/NotoSansSC-VF.ttf",
    "C:/Windows/Fonts/NotoSansJP-VF.ttf",
]

# OCR 默认参数
DEFAULT_CONFIDENCE_THRESHOLD = 0.6
DEFAULT_LANG = "japan"

# 预处理默认参数
CLAHE_CLIP_LIMIT = 2.0
CLAHE_TILE_GRID_SIZE = (8, 8)
BINARIZE_BLOCK_SIZE = 11
BINARIZE_C = 2
DENOISE_H = 10

# 文本框绘制默认参数
DEFAULT_FONT_SIZE = 20
MAX_FONT_SIZE = 32
MIN_FONT_SIZE = 8
CANVAS_BG_COLOR = (255, 255, 255)  # 白色

# 翻译默认参数
DEFAULT_TRANSLATION_MODEL = "deepseek-v4-flash"

# 支持的语言
SUPPORTED_SOURCE_LANGS = {"ja": "日语", "en": "英语", "ko": "韩语"}
SUPPORTED_TARGET_LANGS = {"zh": "中文", "en": "英语", "ja": "日语", "ko": "韩语"}

# 支持的图片格式
SUPPORTED_IMAGE_FORMATS = (".png", ".jpg", ".jpeg", ".bmp", ".tiff", ".webp")
