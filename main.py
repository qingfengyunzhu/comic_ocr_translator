import os
import sys
import tempfile
from pathlib import Path

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QLabel, QFileDialog, QProgressBar, QLineEdit,
    QMessageBox, QStatusBar, QTableWidget, QTableWidgetItem,
    QHeaderView, QDialog, QFormLayout, QDialogButtonBox,
    QScrollArea, QSizePolicy, QFrame, QSplitter,
    QListWidget, QListWidgetItem,
)
from PyQt5.QtCore import Qt, QThread, pyqtSignal, QRect, QPoint, QSize, QTimer
from PyQt5.QtGui import (
    QPixmap, QFont, QPainter, QPen, QColor, QBrush, QCursor,
)

from PIL import Image

from ocr_handler import PaddleOCRCloudClient
from translator import DeepSeekTranslator
from img_builder import ImageBuilder, TextRenderer
from utils.config import load_config, save_config, get_env_api_key
from utils.constants import SUPPORTED_IMAGE_FORMATS
from utils.history import load_history, add_entry
from utils.logger import get_logger

logger = get_logger()

# ==================== 低饱和度配色方案 ====================

C_SIDEBAR = "#323840"
C_SIDEBAR_BTN = "#4a5460"
C_SIDEBAR_BTN_HOVER = "#5d6875"
C_SIDEBAR_PRIMARY = "#8b9aab"
C_SIDEBAR_PRIMARY_HOVER = "#a0b0c0"

C_MAIN_BG = "#f3efe7"
C_MAIN_BORDER = "#d5cfc3"

C_PANEL_BG = "#ede6db"
C_PANEL_ACCENT = "#c4a882"

C_TEXT = "#2b2218"           # 深褐色，高对比
C_TEXT_SECONDARY = "#5c4f3e"  # 次要文字
C_HINT = "#8c7b65"            # 提示文字

C_BOX_COLORS = [
    QColor(190, 130, 110, 170),
    QColor(120, 140, 170, 170),
    QColor(110, 155, 130, 170),
    QColor(200, 155, 110, 170),
    QColor(150, 120, 170, 170),
    QColor(100, 160, 170, 170),
    QColor(180, 120, 140, 170),
    QColor(130, 145, 120, 170),
]
C_BOX_HIGHLIGHT = QColor(195, 155, 105, 200)
C_BOX_HOVER = QColor(195, 155, 105, 140)

SIDEBAR_W = 150
PANEL_W = 420

STYLE = f"""
QMainWindow {{
    background-color: {C_SIDEBAR};
}}
QWidget {{
    font-family: "Microsoft YaHei", "Noto Sans SC", sans-serif;
    font-size: 14px;
    color: {C_TEXT};
}}
"""


# ==================== 设置弹窗 ====================

class SettingsDialog(QDialog):
    def __init__(self, config: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("设置")
        self.setMinimumWidth(460)
        self.setStyleSheet(f"""
            QDialog {{ background: {C_MAIN_BG}; }}
            QLabel {{ color: {C_TEXT}; font-size: 12px; }}
            QLineEdit {{
                padding: 6px 10px; border: 1px solid {C_MAIN_BORDER};
                border-radius: 4px; background: white;
            }}
            QLineEdit:focus {{ border-color: {C_PANEL_ACCENT}; }}
        """)
        self.config = config

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.token_edit = QLineEdit()
        self.token_edit.setEchoMode(QLineEdit.Password)
        self.token_edit.setPlaceholderText("从 AI Studio 获取")
        self.token_edit.setText(
            config.get("ocr_cloud_token", "") or os.getenv("PADDLEOCR_TOKEN", "")
        )
        form.addRow("PaddleOCR Token:", self.token_edit)

        self.api_key_edit = QLineEdit()
        self.api_key_edit.setEchoMode(QLineEdit.Password)
        self.api_key_edit.setPlaceholderText("DeepSeek API Key")
        self.api_key_edit.setText(
            config.get("deepseek_api_key", "") or get_env_api_key()
        )
        form.addRow("DeepSeek API Key:", self.api_key_edit)

        layout.addLayout(form)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(self._save_and_accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

    def _save_and_accept(self):
        self.config["ocr_cloud_token"] = self.token_edit.text()
        self.config["deepseek_api_key"] = self.api_key_edit.text()
        save_config(self.config)
        self.accept()


# ==================== 带框图片预览 ====================

class ImagePreviewWidget(QWidget):
    hovered = pyqtSignal(int, str)   # idx, translation text
    unhovered = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self._pixmap = None
        self._scaled = None
        self._boxes = []
        self._scaled_boxes = []
        self._translations = []
        self._hovered_idx = -1
        self._highlight_idx = -1
        self._offset = QPoint(0, 0)
        self._scale = 1.0
        self._processing = False

        # 缩放平移
        self._zoom = 1.0
        self._pan = QPoint(0, 0)
        self._panning = False
        self._pan_start = QPoint(0, 0)
        self._pan_offset_start = QPoint(0, 0)

        self.setMinimumSize(400, 300)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def set_processing(self, v: bool):
        self._processing = v
        self.update()

    def set_image(self, path: str):
        self._pixmap = QPixmap(path)
        self._boxes = []
        self._scaled_boxes = []
        self._translations = []
        self._hovered_idx = -1
        self._highlight_idx = -1
        self._zoom = 1.0
        self._pan = QPoint(0, 0)
        self._recalc()
        self.update()

    def set_results(self, boxes: list, translations: list):
        self._boxes = boxes
        self._translations = translations
        self._recalc()
        self.update()

    def highlight_box(self, idx: int):
        self._highlight_idx = idx
        self.update()

    def clear_highlight(self):
        self._highlight_idx = -1
        self.update()

    def _recalc(self):
        if self._pixmap is None or self._pixmap.isNull():
            return
        m = 20
        pw = max(1, self.width() - m * 2)
        ph = max(1, self.height() - m * 2)
        self._base_scale = min(pw / self._pixmap.width(), ph / self._pixmap.height())
        self._scale = self._base_scale * self._zoom

        tw = int(self._pixmap.width() * self._scale)
        th = int(self._pixmap.height() * self._scale)
        self._scaled = self._pixmap.scaled(tw, th, Qt.KeepAspectRatio, Qt.SmoothTransformation)

        ox = (self.width() - tw) // 2 + self._pan.x()
        oy = (self.height() - th) // 2 + self._pan.y()
        self._offset = QPoint(ox, oy)

        self._scaled_boxes = []
        for bbox in self._boxes:
            x1, y1, x2, y2 = bbox
            self._scaled_boxes.append((
                int(x1 * self._scale) + ox, int(y1 * self._scale) + oy,
                int(x2 * self._scale) + ox, int(y2 * self._scale) + oy,
            ))

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(C_MAIN_BG))

        if self._processing:
            p.setPen(QColor(C_HINT))
            p.drawText(self.rect(), Qt.AlignCenter, "处理中...")
            return

        if self._scaled is None:
            p.setPen(QColor(C_HINT))
            p.drawText(self.rect(), Qt.AlignCenter, "图片将在此处显示\n滚轮缩放 · 拖拽平移 · 双击还原")
            return

        # 图片阴影
        shadow = QRect(
            self._offset.x() + 2, self._offset.y() + 2,
            self._scaled.width(), self._scaled.height(),
        )
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 20))
        p.drawRoundedRect(shadow, 4, 4)

        # 图片
        p.drawPixmap(self._offset, self._scaled)

        # 文字框
        for i, (sx1, sy1, sx2, sy2) in enumerate(self._scaled_boxes):
            r = QRect(sx1, sy1, sx2 - sx1, sy2 - sy1)
            is_hovered = (i == self._hovered_idx)
            is_hl = (i == self._highlight_idx)

            if is_hovered or is_hl:
                p.setPen(QPen(C_BOX_HIGHLIGHT, 3))
                p.setBrush(QBrush(C_BOX_HOVER))
            else:
                c = C_BOX_COLORS[i % len(C_BOX_COLORS)]
                p.setPen(QPen(c, 2))
                p.setBrush(QBrush(QColor(c.red(), c.green(), c.blue(), 30)))
            p.drawRoundedRect(r, 4, 4)

            # 序号标签
            label = str(i + 1)
            p.setPen(Qt.white)
            p.setBrush(QBrush(QColor(60, 55, 50, 210)))
            fm = p.fontMetrics()
            lw = fm.horizontalAdvance(label) + 8
            lh = fm.height() + 2
            lr = QRect(sx1, sy1 - lh, lw, lh)
            p.drawRoundedRect(lr, 3, 3)
            p.drawText(lr, Qt.AlignCenter, label)

        # hover 气泡
        if self._hovered_idx >= 0 and self._hovered_idx < len(self._translations):
            trans = self._translations[self._hovered_idx]
            if trans:
                self._draw_tooltip(p, trans)

        # 缩放指示器
        if self._zoom != 1.0:
            p.setPen(QColor(C_HINT))
            p.setFont(QFont("Microsoft YaHei", 10))
            p.drawText(self.rect().adjusted(8, 8, -8, -8),
                       Qt.AlignBottom | Qt.AlignRight,
                       f"{int(self._zoom * 100)}%")

    def _draw_tooltip(self, p: QPainter, text: str):
        cursor_pos = self.mapFromGlobal(QCursor.pos())
        x, y = cursor_pos.x() + 14, cursor_pos.y() + 14

        font = QFont("Microsoft YaHei", 16)
        p.setFont(font)
        fm = p.fontMetrics()
        max_w = min(fm.horizontalAdvance(text) + 24, 300)
        avg_cw = max(1, fm.horizontalAdvance("あ"))
        chars_per_line = max(1, int((max_w - 16) / avg_cw))
        wrapped = ""
        line = ""
        for ch in text:
            if len(line) >= chars_per_line:
                wrapped += line + "\n"
                line = ch
            else:
                line += ch
        wrapped += line

        lines = wrapped.split("\n")
        MAX_LINES = 8
        if len(lines) > MAX_LINES:
            lines = lines[:MAX_LINES]
            lines[-1] += "…"

        lh = fm.height() + 2
        total_h = lh * len(lines) + 12
        actual_w = min(max(fm.horizontalAdvance(l) for l in lines) + 16, max_w)

        if x + actual_w > self.width() - 6:
            x = cursor_pos.x() - actual_w - 14
        if y + total_h > self.height() - 6:
            y = cursor_pos.y() - total_h - 14

        r = QRect(x, y, actual_w, total_h)
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(QColor(48, 42, 34, 230)))
        p.drawRoundedRect(r, 6, 6)
        p.setPen(QColor(255, 255, 255))
        p.setFont(font)
        y0 = y + lh - 2
        for line in lines:
            p.drawText(x + 8, y0, line)
            y0 += lh


    def mouseMoveEvent(self, event):
        if self._panning:
            delta = event.pos() - self._pan_start
            self._pan = QPoint(
                self._pan_offset_start.x() + delta.x(),
                self._pan_offset_start.y() + delta.y(),
            )
            self._recalc()
            self.update()
            return

        old = self._hovered_idx
        self._hovered_idx = -1
        pos = event.pos()
        for i, (sx1, sy1, sx2, sy2) in enumerate(self._scaled_boxes):
            if sx1 <= pos.x() <= sx2 and sy1 <= pos.y() <= sy2:
                self._hovered_idx = i
                break
        if self._hovered_idx != old:
            if self._hovered_idx >= 0:
                trans = self._translations[self._hovered_idx] if self._hovered_idx < len(self._translations) else ""
                self.hovered.emit(self._hovered_idx, trans)
            else:
                self.unhovered.emit()
        if self._hovered_idx >= 0:
            self.update()
        super().mouseMoveEvent(event)

    # ---- 缩放平移 ----

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._panning = True
            self._pan_start = event.pos()
            self._pan_offset_start = QPoint(self._pan.x(), self._pan.y())
            self.setCursor(Qt.ClosedHandCursor)
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self._panning:
            self._panning = False
            self.setCursor(Qt.ArrowCursor)
        super().mouseReleaseEvent(event)

    def wheelEvent(self, event):
        old_zoom = self._zoom
        delta = event.angleDelta().y() / 120.0
        self._zoom = max(0.3, min(5.0, self._zoom * (1.0 + delta * 0.35)))
        if old_zoom != self._zoom:
            mp = event.pos()
            cx, cy = self.width() / 2, self.height() / 2
            ratio = self._zoom / old_zoom
            self._pan = QPoint(
                int(ratio * self._pan.x() + (ratio - 1) * (mp.x() - cx)),
                int(ratio * self._pan.y() + (ratio - 1) * (mp.y() - cy)),
            )
        self._recalc()
        self.update()

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._zoom = 1.0
            self._pan = QPoint(0, 0)
            self._recalc()
            self.update()
        super().mouseDoubleClickEvent(event)

    def leaveEvent(self, event):
        if self._hovered_idx >= 0:
            self._hovered_idx = -1
            self.unhovered.emit()
            self.update()
        super().leaveEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._recalc()


# ==================== 后台处理线程 ====================

class ProcessingThread(QThread):
    progress = pyqtSignal(str)
    finished = pyqtSignal(object)
    error = pyqtSignal(str)

    def __init__(self, image_path, ocr_client, translator, renderer):
        super().__init__()
        self.image_path = image_path
        self.ocr_client = ocr_client
        self.translator = translator
        self.renderer = renderer

    def run(self):
        try:
            self.progress.emit("正在 OCR 识别...")
            ocr_results = self.ocr_client.recognize(self.image_path)
            if not ocr_results:
                self.error.emit("OCR 未检测到任何文字")
                return

            texts = [item['text'] for item in ocr_results]
            self.progress.emit(f"正在翻译 {len(texts)} 段文字...")
            translations = self.translator.translate_batch(texts)

            self.progress.emit("正在生成译文图片...")
            canvas = ImageBuilder.from_image(self.image_path)
            canvas = self.renderer.draw_texts_from_ocr(canvas, ocr_results, translations)

            self.progress.emit("处理完成！")
            self.finished.emit({
                'ocr_results': ocr_results,
                'translations': translations,
                'canvas': canvas,
            })
        except Exception as e:
            logger.exception("处理失败")
            self.error.emit(str(e))


# ==================== 主窗口 ====================

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Comic OCR Translator")
        self.setMinimumSize(1100, 650)
        self.resize(1680, 900)

        self.config = load_config()
        self.image_path = ""
        self.ocr_results = []
        self.translations = []
        self.canvas = None
        self._processing = False

        self._init_modules()
        self._init_ui()
        self._apply_config()

    def _init_modules(self):
        self.ocr_client = None
        self.translator = None
        self.renderer = TextRenderer()
        self._init_ocr()
        self._init_translator()

    def _init_ocr(self):
        try:
            token = self.config.get("ocr_cloud_token", "") or os.getenv("PADDLEOCR_TOKEN", "")
            self.ocr_client = PaddleOCRCloudClient(token=token) if token else PaddleOCRCloudClient(token="")
            self.ocr_ready = bool(token)
        except Exception as e:
            self.ocr_ready = False
            logger.warning("OCR 初始化失败: %s", e)

    def _init_translator(self):
        api_key = get_env_api_key() or self.config.get("deepseek_api_key", "")
        self.translator = DeepSeekTranslator(
            api_key=api_key,
            base_url=self.config.get("deepseek_base_url", "https://api.deepseek.com"),
            model=self.config.get("translation_model", "deepseek-v4-flash"),
        )

    # ==================== UI ====================

    def _init_ui(self):
        app.setStyleSheet(STYLE)
        central = QWidget()
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ---- 左侧工具栏 ----
        self._build_sidebar(root)

        # ---- 中间主区域 ----
        self._build_main_area(root)

        # ---- 右侧面板 ----
        self._build_right_panel(root)

    def _build_sidebar(self, root):
        sidebar = QFrame()
        sidebar.setFixedWidth(SIDEBAR_W)
        sidebar.setStyleSheet(f"background: {C_SIDEBAR}; border: none;")
        sl = QVBoxLayout(sidebar)
        sl.setContentsMargins(10, 16, 10, 16)
        sl.setSpacing(8)

        btn_style = f"""
            QPushButton {{
                background: {C_SIDEBAR_BTN}; border: none; border-radius: 8px;
                color: #d0cbc4; font-size: 13px; padding: 11px 10px;
                text-align: left;
            }}
            QPushButton:hover {{ background: {C_SIDEBAR_BTN_HOVER}; color: #fff; }}
        """
        primary_style = f"""
            QPushButton {{
                background: #c97a4a; border: none; border-radius: 10px;
                color: #fff; font-size: 15px; font-weight: bold;
                padding: 16px 10px;
            }}
            QPushButton:hover {{ background: #d48a58; }}
        """

        self.btn_open = QPushButton("选择图片")
        self.btn_open.setCursor(Qt.PointingHandCursor)
        self.btn_open.setStyleSheet(btn_style)
        self.btn_open.clicked.connect(self._open_image)
        sl.addWidget(self.btn_open)

        self.btn_paste = QPushButton("粘贴图片")
        self.btn_paste.setCursor(Qt.PointingHandCursor)
        self.btn_paste.setStyleSheet(btn_style)
        self.btn_paste.clicked.connect(self._paste_from_clipboard)
        sl.addWidget(self.btn_paste)

        sl.addSpacing(16)

        self.btn_process = QPushButton("开始处理")
        self.btn_process.setCursor(Qt.PointingHandCursor)
        self.btn_process.setStyleSheet(primary_style)
        self.btn_process.clicked.connect(self._start_processing)
        sl.addWidget(self.btn_process)

        sl.addSpacing(20)

        self.btn_export = QPushButton("导出文本")
        self.btn_export.setCursor(Qt.PointingHandCursor)
        self.btn_export.setStyleSheet(btn_style)
        self.btn_export.setEnabled(False)
        self.btn_export.clicked.connect(self._export_text)
        sl.addWidget(self.btn_export)

        self.btn_settings = QPushButton("设置")
        self.btn_settings.setCursor(Qt.PointingHandCursor)
        self.btn_settings.setStyleSheet(btn_style)
        self.btn_settings.clicked.connect(self._show_settings)
        sl.addWidget(self.btn_settings)

        # --- 历史记录 ---
        hist_label = QLabel("历史记录")
        hist_label.setStyleSheet(f"color: {C_HINT}; font-size: 11px; padding: 4px 6px 0 6px;")
        sl.addWidget(hist_label)

        self.history_list = QListWidget()
        self.history_list.setStyleSheet(f"""
            QListWidget {{
                background: transparent; border: none; color: #b5b0a8;
                font-size: 11px;
            }}
            QListWidget::item {{
                padding: 5px 6px; border-radius: 4px;
            }}
            QListWidget::item:hover {{
                background: {C_SIDEBAR_BTN_HOVER}; color: #fff;
            }}
            QListWidget::item:selected {{
                background: {C_SIDEBAR_PRIMARY}; color: #fff;
            }}
        """)
        self.history_list.itemClicked.connect(self._on_history_clicked)
        sl.addWidget(self.history_list, 1)

        self._refresh_history_list()

        root.addWidget(sidebar)

    def _build_main_area(self, root):
        self.main_area = QFrame()
        self.main_area.setStyleSheet(f"background: {C_MAIN_BG}; border: none;")
        ml = QVBoxLayout(self.main_area)
        ml.setContentsMargins(8, 8, 8, 6)
        ml.setSpacing(0)

        # 图片预览（可滚动）
        self.image_preview = ImagePreviewWidget()
        self.image_preview.hovered.connect(self._on_box_hovered)
        self.image_preview.unhovered.connect(self._on_box_unhovered)
        ml.addWidget(self.image_preview, 1)

        # 提示条
        self.hint_bar = QLabel("Ctrl+V 粘贴图片  |  选择图片后点击 ▶ 开始处理")
        self.hint_bar.setAlignment(Qt.AlignCenter)
        self.hint_bar.setStyleSheet(f"""
            color: {C_HINT}; font-size: 11px;
            padding: 6px; background: transparent; border: none;
        """)
        ml.addWidget(self.hint_bar)

        # 进度条
        self.progress = QProgressBar()
        self.progress.setMaximum(0)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(3)
        self.progress.setStyleSheet(f"""
            QProgressBar {{ background: transparent; border: none; }}
            QProgressBar::chunk {{ background: {C_PANEL_ACCENT}; border-radius: 1px; }}
        """)
        self.progress.hide()
        ml.addWidget(self.progress)

        root.addWidget(self.main_area, 1)

    def _build_right_panel(self, root):
        self.right_panel = QFrame()
        self.right_panel.setFixedWidth(PANEL_W)
        self.right_panel.setStyleSheet(f"""
            QFrame {{ background: {C_PANEL_BG}; border: none; }}
        """)

        rl = QVBoxLayout(self.right_panel)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(0)

        splitter = QSplitter(Qt.Vertical)

        # ---- 上半：译文浮窗 ----
        trans_panel = QFrame()
        tpl = QVBoxLayout(trans_panel)
        tpl.setContentsMargins(16, 10, 16, 6)

        self.trans_title = QLabel("译文")
        self.trans_title.setStyleSheet(f"color: {C_TEXT}; font-size: 16px; font-weight: bold;")
        tpl.addWidget(self.trans_title)

        self.trans_text = QLabel("将鼠标悬停在图片上的文字框")
        self.trans_text.setWordWrap(True)
        self.trans_text.setAlignment(Qt.AlignTop)
        self.trans_text.setStyleSheet(f"color: {C_TEXT}; font-size: 22px; line-height: 1.4;")
        tpl.addWidget(self.trans_text, 1)

        self.orig_label = QLabel("")
        self.orig_label.setWordWrap(True)
        self.orig_label.setStyleSheet(f"color: {C_TEXT_SECONDARY}; font-size: 15px;")
        tpl.addWidget(self.orig_label)

        splitter.addWidget(trans_panel)

        # ---- 下半：识别结果表格 ----
        table_frame = QFrame()
        tbp = QVBoxLayout(table_frame)
        tbp.setContentsMargins(8, 0, 8, 8)

        header = QLabel("识别结果")
        header.setStyleSheet(f"color: {C_TEXT_SECONDARY}; font-size: 11px; font-weight: bold; padding: 4px 4px;")
        tbp.addWidget(header)

        self.table = QTableWidget()
        self.table.setColumnCount(3)
        self.table.setHorizontalHeaderLabels(["#", "原文", "译文"])
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.Fixed)
        hdr.setSectionResizeMode(1, QHeaderView.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.setColumnWidth(0, 36)
        self.table.setEditTriggers(QTableWidget.DoubleClicked)
        self.table.setWordWrap(True)
        self.table.setTextElideMode(Qt.ElideNone)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.SingleSelection)
        self.table.currentCellChanged.connect(self._on_table_row_changed)
        self.table.setStyleSheet(f"""
            QTableWidget {{
                background: transparent; border: none; gridline-color: {C_MAIN_BORDER};
            }}
            QTableWidget::item {{
                padding: 6px 8px; color: {C_TEXT}; font-size: 16px;
            }}
            QTableWidget::item:selected {{
                background: {C_PANEL_ACCENT}; color: #fff;
            }}
            QHeaderView::section {{
                background: transparent; border: none;
                border-bottom: 1px solid {C_MAIN_BORDER};
                padding: 6px 8px; color: {C_TEXT_SECONDARY};
                font-size: 13px; font-weight: bold;
            }}
        """)
        self.table.verticalHeader().setVisible(False)
        tbp.addWidget(self.table)

        splitter.addWidget(table_frame)
        splitter.setSizes([160, 460])

        rl.addWidget(splitter, 1)

        root.addWidget(self.right_panel)

    # ==================== 右侧面板切换 ====================

    # ==================== 图片框 / 译文浮窗联动 ====================

    def _on_box_hovered(self, idx: int, trans: str):
        # 显示原文 + 译文
        if idx < len(self.ocr_results):
            orig = self.ocr_results[idx]['text']
            self.orig_label.setText(orig)
            self.trans_title.setText(f"译文  #{idx + 1}")
        else:
            self.orig_label.setText("")
            self.trans_title.setText("译文")

        self.trans_text.setText(trans if trans else "（翻译未完成）")

        # 高亮表格
        if idx < self.table.rowCount():
            self.table.selectRow(idx)

    def _on_box_unhovered(self):
        self.trans_title.setText("译文")
        self.trans_text.setText("将鼠标悬停在图片上的文字框")
        self.orig_label.setText("")
        self.table.clearSelection()
        self.image_preview.clear_highlight()

    def _on_table_row_changed(self, row: int, _col: int, _pr: int, _pc: int):
        if row >= 0:
            self.image_preview.highlight_box(row)
        else:
            self.image_preview.clear_highlight()

    # ==================== 剪贴板 ====================

    def _paste_from_clipboard(self):
        cb = QApplication.clipboard()
        mime = cb.mimeData()
        if mime.hasImage():
            img = cb.image()
            if img.isNull():
                QMessageBox.warning(self, "提示", "剪贴板中没有有效图片")
                return
            tmp = tempfile.NamedTemporaryFile(suffix=".png", delete=False)
            tmp.close()
            img.save(tmp.name, "PNG")
            self._load_image(tmp.name)
        elif mime.hasUrls():
            path = mime.urls()[0].toLocalFile()
            if os.path.isfile(path):
                self._load_image(path)
            else:
                QMessageBox.warning(self, "提示", "剪贴板中没有有效的图片文件")
        else:
            QMessageBox.warning(self, "提示", "剪贴板中没有图片\n（请先截图或复制图片）")

    def keyPressEvent(self, event):
        if event.modifiers() == Qt.ControlModifier and event.key() == Qt.Key_V:
            self._paste_from_clipboard()
        else:
            super().keyPressEvent(event)

    # ==================== 业务逻辑 ====================

    def _show_settings(self):
        dlg = SettingsDialog(self.config, self)
        if dlg.exec_() == QDialog.Accepted:
            self.config = load_config()
            self._init_ocr()
            self._init_translator()

    def _load_image(self, file_path: str):
        self.image_path = file_path
        self.ocr_results = []
        self.translations = []
        self.canvas = None
        self.image_preview.set_image(file_path)
        self.hint_bar.setText(f"已选择: {os.path.basename(file_path)}  |  点击 开始处理")

    def _open_image(self):
        exts = ' '.join('*' + e for e in SUPPORTED_IMAGE_FORMATS)
        path, _ = QFileDialog.getOpenFileName(self, "选择图片", "", f"图片 ({exts})")
        if path:
            self._load_image(path)

    def _start_processing(self):
        if not self.image_path:
            return

        token = self.config.get("ocr_cloud_token", "") or os.getenv("PADDLEOCR_TOKEN", "")
        if not token:
            QMessageBox.warning(self, "提示", "请在设置中配置 PaddleOCR Token")
            self._show_settings()
            return

        api_key = self.config.get("deepseek_api_key", "") or get_env_api_key()
        if not api_key:
            QMessageBox.warning(self, "提示", "请在设置中配置 DeepSeek API Key")
            self._show_settings()
            return

        self._processing = True
        self.btn_process.setEnabled(False)
        self.btn_open.setEnabled(False)
        self.btn_paste.setEnabled(False)
        self.progress.show()
        self.hint_bar.setText("处理中...")
        self.image_preview.set_processing(True)

        self.ocr_client = PaddleOCRCloudClient(token=token)
        self.ocr_client.set_progress_callback(
            lambda s, m: self.hint_bar.setText(f"[{s}] {m}")
        )
        self.translator.api_key = api_key

        self.thread = ProcessingThread(
            self.image_path, self.ocr_client, self.translator, self.renderer,
        )
        self.thread.progress.connect(lambda m: self.hint_bar.setText(m))
        self.thread.finished.connect(self._on_finished)
        self.thread.error.connect(self._on_error)
        self.thread.start()

    def _on_finished(self, result):
        self._processing = False
        self.btn_process.setEnabled(True)
        self.btn_open.setEnabled(True)
        self.btn_paste.setEnabled(True)
        self.btn_export.setEnabled(True)
        self.progress.hide()
        self.hint_bar.setText("处理完成！鼠标悬停图片文字框可查看对应译文")
        self.image_preview.set_processing(False)

        self.ocr_results = result['ocr_results']
        self.translations = result['translations']
        self.canvas = result['canvas']

        boxes = [item['bbox'] for item in self.ocr_results]
        self.image_preview.set_results(boxes, self.translations)
        self._update_table()

        # 保存到历史记录
        add_entry(self.image_path, self.ocr_results, self.translations)
        self._refresh_history_list()

    def _on_error(self, msg):
        self._processing = False
        self.btn_process.setEnabled(True)
        self.btn_open.setEnabled(True)
        self.btn_paste.setEnabled(True)
        self.progress.hide()
        self.image_preview.set_processing(False)
        self.hint_bar.setText(f"处理失败: {msg}")
        QMessageBox.critical(self, "处理失败", msg)

    def _update_table(self):
        self.table.setRowCount(len(self.ocr_results))
        for i, (item, trans) in enumerate(zip(self.ocr_results, self.translations)):
            seq = QTableWidgetItem(str(i + 1))
            seq.setTextAlignment(Qt.AlignCenter)
            self.table.setItem(i, 0, seq)
            self.table.setItem(i, 1, QTableWidgetItem(item['text']))
            self.table.setItem(i, 2, QTableWidgetItem(trans))

    def _export_text(self):
        if not self.ocr_results or not self.image_path:
            return
        base = os.path.splitext(os.path.basename(self.image_path))[0]
        out_dir = os.path.dirname(self.image_path)

        txt_path = os.path.join(out_dir, f"{base}_ocr.txt")
        with open(txt_path, "w", encoding="utf-8") as f:
            f.write("原文：\n")
            for item in self.ocr_results:
                f.write(f"{item['text']}\n\n")
            f.write("翻译：\n")
            for t in self.translations:
                f.write(f"{t.replace(chr(92)+'n', chr(10))}\n\n")

        img_path = os.path.join(out_dir, f"{base}_translated.png")
        if self.canvas:
            self.canvas.save(img_path, "PNG")

        self.hint_bar.setText(
            f"已导出: {os.path.basename(txt_path)}  +  {os.path.basename(img_path)}"
        )

    def _apply_config(self):
        api_key = get_env_api_key() or self.config.get("deepseek_api_key", "")
        self.translator.api_key = api_key
        token = self.config.get("ocr_cloud_token", "") or os.getenv("PADDLEOCR_TOKEN", "")
        if token:
            self.ocr_client = PaddleOCRCloudClient(token=token)
            self.ocr_ready = True

    # ==================== 历史记录 ====================

    def _refresh_history_list(self):
        self.history_list.clear()
        for entry in load_history():
            item = QListWidgetItem(entry.get("image_name", "?"))
            item.setData(Qt.UserRole, entry)
            self.history_list.addItem(item)

    def _on_history_clicked(self, item: QListWidgetItem):
        entry = item.data(Qt.UserRole)
        if not entry:
            return
        img_path = entry.get("image_path", "")
        if not os.path.exists(img_path):
            QMessageBox.warning(self, "提示", "图片文件已不存在")
            return

        self.image_path = img_path
        self.ocr_results = entry.get("ocr_results", [])
        self.translations = entry.get("translations", [])

        self.image_preview.set_image(img_path)
        boxes = [r['bbox'] for r in self.ocr_results]
        self.image_preview.set_results(boxes, self.translations)
        self._update_table()
        self.btn_export.setEnabled(True)
        self.hint_bar.setText(f"历史记录: {os.path.basename(img_path)}")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.image_preview._recalc()


def main():
    global app
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setFont(QFont("Microsoft YaHei", 12))
    window = MainWindow()
    window.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
