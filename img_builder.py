import os
import textwrap
from PIL import Image, ImageDraw, ImageFont
from utils.constants import (
    FONT_CANDIDATES, DEFAULT_FONT_SIZE, MAX_FONT_SIZE,
    MIN_FONT_SIZE, CANVAS_BG_COLOR,
)
from utils.logger import get_logger

logger = get_logger()


def _find_font() -> str:
    """查找系统中可用的中文字体"""
    for path in FONT_CANDIDATES:
        if os.path.exists(path):
            return path
    logger.warning("未找到中文字体，将使用 Pillow 默认字体")
    return ""


class ImageBuilder:
    """空白画布生成"""

    @staticmethod
    def create_canvas(width: int, height: int, bg_color=CANVAS_BG_COLOR) -> Image.Image:
        return Image.new("RGB", (width, height), bg_color)

    @staticmethod
    def from_image(image_path: str) -> Image.Image:
        """根据原图尺寸创建等大的空白画布"""
        with Image.open(image_path) as img:
            width, height = img.size
        return Image.new("RGB", (width, height), CANVAS_BG_COLOR)


class TextRenderer:
    """文本绘制：自动换行 + 字号自适应"""

    def __init__(
        self,
        font_path: str = "",
        default_font_size: int = DEFAULT_FONT_SIZE,
        max_font_size: int = MAX_FONT_SIZE,
        min_font_size: int = MIN_FONT_SIZE,
    ):
        self.font_path = font_path or _find_font()
        self.default_font_size = default_font_size
        self.max_font_size = max_font_size
        self.min_font_size = min_font_size

    def _get_font(self, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
        if self.font_path:
            try:
                return ImageFont.truetype(self.font_path, size)
            except OSError:
                pass
        return ImageFont.load_default()

    def _find_optimal_size(
        self, text: str, max_w: int, max_h: int,
    ) -> int:
        """二分查找给定区域内的最大字号"""
        lo, hi = self.min_font_size, self.max_font_size
        best = lo

        while lo <= hi:
            mid = (lo + hi) // 2
            font = self._get_font(mid)
            dummy = Image.new("RGB", (1, 1))
            draw = ImageDraw.Draw(dummy)
            wrapped = self._wrap_text(text, max_w, font, draw)

            # 计算换行后的实际尺寸
            total_h = 0
            max_line_w = 0
            for line in wrapped.split("\n"):
                bbox = draw.textbbox((0, 0), line, font=font)
                max_line_w = max(max_line_w, bbox[2] - bbox[0])
                total_h += bbox[3] - bbox[1] + 4  # 行间距 4px

            if max_line_w <= max_w and total_h <= max_h:
                best = mid
                lo = mid + 1
            else:
                hi = mid - 1

        return best

    def _wrap_text(
        self, text: str, max_w: int,
        font: ImageFont.FreeTypeFont, draw: ImageDraw.Draw,
    ) -> str:
        """根据像素宽度自动换行，同时保留原文中的显式换行 (\n)"""
        if not text:
            return ""

        # 先按显式换行符分割
        paragraphs = text.split("\n")
        all_lines = []

        for para in paragraphs:
            if not para:
                all_lines.append("")
                continue
            # 每段再按像素宽度自动换行
            current_line = ""
            for char in para:
                test_line = current_line + char
                bbox = draw.textbbox((0, 0), test_line, font=font)
                if bbox[2] - bbox[0] > max_w and current_line:
                    all_lines.append(current_line)
                    current_line = char
                else:
                    current_line = test_line
            if current_line:
                all_lines.append(current_line)

        return "\n".join(all_lines)

    def draw_text_in_region(
        self,
        image: Image.Image,
        text: str,
        bbox: tuple,
        fill_color: str = "black",
        bg_fill: tuple | None = None,
    ) -> Image.Image:
        """
        在指定区域绘制译文。

        Args:
            image: PIL Image 对象
            text: 译文文本
            bbox: (x1, y1, x2, y2) 目标区域
            fill_color: 文字颜色
            bg_fill: 背景填充色 (r, g, b, a)，None 则不填充背景
        """
        x1, y1, x2, y2 = bbox
        region_w = x2 - x1
        region_h = y2 - y1

        if region_w <= 0 or region_h <= 0:
            return image

        # 查找最优字号
        font_size = self._find_optimal_size(text, region_w, region_h)
        font = self._get_font(font_size)
        draw = ImageDraw.Draw(image)

        # 自动换行
        wrapped = self._wrap_text(text, region_w, font, draw)

        # 计算文本实际高度
        total_h = 0
        for line in wrapped.split("\n"):
            b = draw.textbbox((0, 0), line, font=font)
            total_h += b[3] - b[1] + 4

        # 垂直居中
        start_y = y1 + max(0, (region_h - total_h) // 2)

        # 绘制半透明背景
        if bg_fill:
            bg_bbox = (x1 - 4, start_y - 4, x2 + 4, start_y + total_h + 4)
            overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
            overlay_draw = ImageDraw.Draw(overlay)
            overlay_draw.rounded_rectangle(bg_bbox, radius=8, fill=bg_fill)
            image = image.convert("RGBA")
            image = Image.alpha_composite(image, overlay)
            draw = ImageDraw.Draw(image)

        # 逐行绘制
        y = start_y
        for line in wrapped.split("\n"):
            draw.text((x1, y), line, font=font, fill=fill_color)
            b = draw.textbbox((0, 0), line, font=font)
            y += b[3] - b[1] + 4

        return image

    def draw_texts_from_ocr(
        self,
        canvas: Image.Image,
        ocr_results: list[dict],
        translations: list[str],
        fill_color: str = "black",
        with_background: bool = True,
    ) -> Image.Image:
        """
        批量绘制译文：将 OCR 结果和翻译一一对应绘制到画布上。

        Args:
            canvas: 空白画布
            ocr_results: OCR 识别结果 [{'bbox': (x1,y1,x2,y2), ...}, ...]
            translations: 译文列表
            fill_color: 文字颜色
            with_background: 是否绘制半透明背景
        """
        for item, translation in zip(ocr_results, translations):
            bbox = item.get("bbox")
            if not bbox:
                continue

            bg = None
            if with_background:
                bg = (255, 255, 255, 200)  # 半透明白色

            self.draw_text_in_region(
                canvas, translation, bbox,
                fill_color=fill_color, bg_fill=bg,
            )

        return canvas
