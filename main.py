import os
import sys
from pathlib import Path

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QLabel, QFileDialog, QProgressBar, QGroupBox,
    QSpinBox, QDoubleSpinBox, QTabWidget, QSplitter, QLineEdit,
    QMessageBox, QStatusBar, QTableWidget, QTableWidgetItem,
    QHeaderView, QComboBox, QScrollArea,
)
from PyQt5.QtCore import Qt, QThread, pyqtSignal, QRect, QPoint, QTimer
from PyQt5.QtGui import (
    QPixmap, QFont, QPainter, QPen, QColor, QBrush, QImage,
)

from PIL import Image

from ocr_handler import PaddleOCRCloudClient
from translator import DeepSeekTranslator
from img_builder import ImageBuilder, TextRenderer
from utils.config import load_config, save_config, get_env_api_key
from utils.constants import SUPPORTED_IMAGE_FORMATS
from utils.logger import get_logger

logger = get_logger()

# 每个文字块的边框颜色（循环使用）
BOX_COLORS = [
    QColor(220, 50, 50, 180),
    QColor(50, 150, 220, 180),
    QColor(50, 180, 80, 180),
    QColor(220, 160, 30, 180),
    QColor(160, 50, 200, 180),
    QColor(30, 180, 180, 180),
    QColor(220, 90, 130, 180),
    QColor(100, 140, 60, 180),
]
HIGHLIGHT_COLOR = QColor(255, 220, 40, 220)
BOX_LINE_WIDTH = 2


# ==================== 带框图片预览组件 ====================

class ImagePreviewWidget(QWidget):
    """图片预览 + OCR 文字框叠加 + 鼠标交互"""

    hovered = pyqtSignal(int)       # 鼠标悬停在某个框上
    unhovered = pyqtSignal()        # 鼠标离开所有框

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self._pixmap = None
        self._scaled_pixmap = None
        self._boxes = []          # [(x1,y1,x2,y2), ...] 原始坐标
        self._scaled_boxes = []   # 缩放后的屏幕坐标
        self._hovered_idx = -1
        self._highlight_idx = -1
        self._image_offset = QPoint(0, 0)
        self._scale = 1.0
        self.setMinimumWidth(400)
        self.setStyleSheet("background-color: #f0f0f0; border: 1px solid #ccc;")

    def set_image(self, path: str):
        self._pixmap = QPixmap(path)
        self._boxes = []
        self._scaled_boxes = []
        self._hovered_idx = -1
        self._highlight_idx = -1
        self._update_scaled()
        self.update()

    def set_boxes(self, boxes: list):
        """设置文字框（原始图像坐标）"""
        self._boxes = boxes
        self._update_scaled()
        self.update()

    def highlight_box(self, idx: int):
        self._highlight_idx = idx
        self.update()

    def clear_highlight(self):
        self._highlight_idx = -1
        self.update()

    def _update_scaled(self):
        if self._pixmap is None or self._pixmap.isNull():
            return
        pw = self.width() - 4
        ph = self.height() - 4
        scaled = self._pixmap.scaled(pw, ph, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self._scaled_pixmap = scaled

        self._scale = scaled.width() / self._pixmap.width()
        ox = (self.width() - scaled.width()) // 2
        oy = (self.height() - scaled.height()) // 2
        self._image_offset = QPoint(ox, oy)

        self._scaled_boxes = []
        for bbox in self._boxes:
            x1, y1, x2, y2 = bbox
            sx1 = int(x1 * self._scale) + ox
            sy1 = int(y1 * self._scale) + oy
            sx2 = int(x2 * self._scale) + ox
            sy2 = int(y2 * self._scale) + oy
            self._scaled_boxes.append((sx1, sy1, sx2, sy2))

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        # 背景
        painter.fillRect(self.rect(), QColor(240, 240, 240))

        if self._scaled_pixmap is None:
            painter.setPen(QColor(150, 150, 150))
            painter.drawText(
                self.rect(), Qt.AlignCenter, "请选择一张图片（Ctrl+V 可从剪贴板粘贴）"
            )
            return

        # 绘制图片
        painter.drawPixmap(self._image_offset, self._scaled_pixmap)

        # 绘制文字框
        for i, (sx1, sy1, sx2, sy2) in enumerate(self._scaled_boxes):
            rect = QRect(sx1, sy1, sx2 - sx1, sy2 - sy1)

            is_hovered = (i == self._hovered_idx)
            is_highlighted = (i == self._highlight_idx)

            if is_hovered or is_highlighted:
                # 高亮填充
                painter.setBrush(QBrush(QColor(255, 255, 0, 60)))
                painter.setPen(QPen(HIGHLIGHT_COLOR, 3))
            else:
                color = BOX_COLORS[i % len(BOX_COLORS)]
                painter.setBrush(QBrush(QColor(color.red(), color.green(), color.blue(), 25)))
                painter.setPen(QPen(color, BOX_LINE_WIDTH))

            painter.drawRect(rect)

            # 序号标签
            label = str(i + 1)
            painter.setPen(Qt.white)
            painter.setBrush(QBrush(QColor(40, 40, 40, 220)))
            fm = painter.fontMetrics()
            lw = fm.horizontalAdvance(label) + 8
            lh = fm.height() + 2
            painter.drawRoundedRect(sx1, sy1 - lh, lw, lh, 3, 3)
            painter.drawText(sx1 + 4, sy1 - 3, label)

    def mouseMoveEvent(self, event):
        old_idx = self._hovered_idx
        self._hovered_idx = -1

        pos = event.pos()
        for i, (sx1, sy1, sx2, sy2) in enumerate(self._scaled_boxes):
            if sx1 <= pos.x() <= sx2 and sy1 <= pos.y() <= sy2:
                self._hovered_idx = i
                break

        if self._hovered_idx != old_idx:
            if self._hovered_idx >= 0:
                self.hovered.emit(self._hovered_idx)
            else:
                self.unhovered.emit()
            self.update()

        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        if self._hovered_idx >= 0:
            self._hovered_idx = -1
            self.unhovered.emit()
            self.update()
        super().leaveEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update_scaled()


# ==================== 后台处理线程 ====================

class ProcessingThread(QThread):
    progress = pyqtSignal(str)
    finished = pyqtSignal(object)
    error = pyqtSignal(str)
    step_progress = pyqtSignal(int, int)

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
            self.step_progress.emit(1, 3)

            texts = [item['text'] for item in ocr_results]
            self.progress.emit(f"正在翻译 {len(texts)} 段文字...")
            translations = self.translator.translate_batch(texts)
            self.step_progress.emit(2, 3)

            self.progress.emit("正在生成译文图片...")
            canvas = ImageBuilder.from_image(self.image_path)
            canvas = self.renderer.draw_texts_from_ocr(
                canvas, ocr_results, translations,
            )
            self.step_progress.emit(3, 3)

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
        self.setWindowTitle("Comic OCR Translator - 日漫 OCR 翻译工具")
        self.setMinimumSize(1400, 800)

        self.config = load_config()
        self.image_path = ""
        self.canvas = None
        self.ocr_results = []
        self.translations = []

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
            token = (
                self.config.get("ocr_cloud_token", "")
                or os.getenv("PADDLEOCR_TOKEN", "")
            )
            if token:
                self.ocr_client = PaddleOCRCloudClient(token=token)
                self.ocr_status = "ready"
            else:
                self.ocr_client = PaddleOCRCloudClient(token="")
                self.ocr_status = "unconfigured"
        except Exception as e:
            self.ocr_status = "error"
            logger.warning("OCR 初始化失败: %s", e)

    def _init_translator(self):
        api_key = get_env_api_key() or self.config.get("deepseek_api_key", "")
        base_url = self.config.get("deepseek_base_url", "https://api.deepseek.com")
        self.translator = DeepSeekTranslator(
            api_key=api_key,
            base_url=base_url,
            model=self.config.get("translation_model", "deepseek-v4-flash"),
        )

    # ==================== UI 构建 ====================

    def _init_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QVBoxLayout(central)

        # --- Toolbar ---
        toolbar = QHBoxLayout()
        self.btn_open = QPushButton("选择图片")
        self.btn_open.clicked.connect(self._open_image)
        self.btn_paste = QPushButton("从剪贴板粘贴")
        self.btn_paste.clicked.connect(self._paste_from_clipboard)
        self.btn_process = QPushButton("开始处理")
        self.btn_process.clicked.connect(self._start_processing)
        self.btn_process.setEnabled(False)
        self.btn_save_text = QPushButton("导出文本")
        self.btn_save_text.clicked.connect(self._export_text)
        self.btn_save_text.setEnabled(False)

        toolbar.addWidget(self.btn_open)
        toolbar.addWidget(self.btn_paste)
        toolbar.addWidget(self.btn_process)
        toolbar.addWidget(self.btn_save_text)
        toolbar.addStretch()
        main_layout.addLayout(toolbar)

        # --- Center: Splitter ---
        splitter = QSplitter(Qt.Horizontal)

        # 左侧：带文字框的图片预览
        self.image_preview = ImagePreviewWidget()
        self.image_preview.hovered.connect(self._on_box_hovered)
        self.image_preview.unhovered.connect(self._on_box_unhovered)
        splitter.addWidget(self.image_preview)

        # 右侧：标签页
        self.tabs = QTabWidget()

        self._create_settings_tab()
        self.tabs.addTab(self.settings_tab, "设置")

        self._create_results_tab()
        self.tabs.addTab(self.results_tab, "识别结果")

        splitter.addWidget(self.tabs)
        splitter.setSizes([600, 600])
        main_layout.addWidget(splitter)

        # --- Status bar ---
        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)
        self.progress_bar = QProgressBar()
        self.progress_bar.setMaximum(3)
        self.progress_bar.setVisible(False)
        self.status_bar.addPermanentWidget(self.progress_bar)

        self._update_status_bar()

    def _create_settings_tab(self):
        self.settings_tab = QWidget()
        layout = QVBoxLayout(self.settings_tab)

        ocr_group = QGroupBox("OCR 设置 - PaddleOCR Cloud")
        ocr_layout = QVBoxLayout(ocr_group)

        tk = QHBoxLayout()
        tk.addWidget(QLabel("Token:"))
        self.input_token = QLineEdit()
        self.input_token.setEchoMode(QLineEdit.Password)
        self.input_token.setPlaceholderText("从 AI Studio 获取")
        tk.addWidget(self.input_token)
        ocr_layout.addLayout(tk)

        tk_hint = QLabel(
            "获取地址：<a href='https://aistudio.baidu.com/paddleocr/task/setting'>"
            "aistudio.baidu.com/paddleocr/task/setting</a>"
            "  | 每日免费 3,000 页"
        )
        tk_hint.setOpenExternalLinks(True)
        tk_hint.setStyleSheet("color: #888; font-size: 11px;")
        ocr_layout.addWidget(tk_hint)

        layout.addWidget(ocr_group)

        trans_group = QGroupBox("翻译设置 - DeepSeek")
        trans_layout = QVBoxLayout(trans_group)
        r3 = QHBoxLayout()
        r3.addWidget(QLabel("API Key:"))
        self.input_api_key = QLineEdit()
        self.input_api_key.setEchoMode(QLineEdit.Password)
        self.input_api_key.setPlaceholderText("输入 DeepSeek API Key")
        self.input_api_key.textChanged.connect(
            lambda v: self._on_config_change("deepseek_api_key", v)
        )
        r3.addWidget(self.input_api_key)
        trans_layout.addLayout(r3)
        r4 = QHBoxLayout()
        r4.addWidget(QLabel("Base URL:"))
        self.input_base_url = QLineEdit()
        self.input_base_url.setText(
            self.config.get("deepseek_base_url", "https://api.deepseek.com")
        )
        self.input_base_url.textChanged.connect(
            lambda v: self._on_config_change("deepseek_base_url", v)
        )
        r4.addWidget(self.input_base_url)
        trans_layout.addLayout(r4)
        layout.addWidget(trans_group)

        out_group = QGroupBox("输出设置")
        out_layout = QVBoxLayout(out_group)
        r5 = QHBoxLayout()
        r5.addWidget(QLabel("字体大小:"))
        self.spin_font = QSpinBox()
        self.spin_font.setRange(8, 48)
        self.spin_font.setValue(self.config.get("default_font_size", 20))
        self.spin_font.valueChanged.connect(
            lambda v: self._on_config_change("default_font_size", v)
        )
        r5.addWidget(self.spin_font)
        r5.addStretch()
        out_layout.addLayout(r5)
        layout.addWidget(out_group)

        layout.addStretch()
        self.btn_save_config = QPushButton("保存配置")
        self.btn_save_config.clicked.connect(lambda: self._save_config_to_file())
        layout.addWidget(self.btn_save_config)

    def _create_results_tab(self):
        self.results_tab = QWidget()
        layout = QVBoxLayout(self.results_tab)

        self.table = QTableWidget()
        self.table.setColumnCount(3)
        self.table.setHorizontalHeaderLabels([
            "序号", "原文（日文）", "译文（中文）"
        ])
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.Fixed)
        hdr.setSectionResizeMode(1, QHeaderView.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.setColumnWidth(0, 40)
        self.table.setEditTriggers(QTableWidget.DoubleClicked)
        self.table.setWordWrap(True)
        self.table.setTextElideMode(Qt.ElideNone)
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.SingleSelection)
        self.table.currentCellChanged.connect(self._on_table_row_changed)
        layout.addWidget(self.table)

        hint = QLabel(
            "提示：鼠标悬停图片上的文字框可高亮对应行；"
            "点击表格行可高亮图片上的对应框；"
            "Ctrl+V 可从剪贴板粘贴图片"
        )
        hint.setStyleSheet("color: #888; font-size: 11px;")
        layout.addWidget(hint)

    # ==================== 图片框 / 表格 联动 ====================

    def _on_box_hovered(self, idx: int):
        """图片上的框被悬停 → 高亮表格对应行"""
        if idx < self.table.rowCount():
            self.table.selectRow(idx)
            self.table.scrollToItem(
                self.table.item(idx, 0),
                QTableWidget.PositionAtCenter,
            )

    def _on_box_unhovered(self):
        """鼠标离开所有框 → 取消表格选择"""
        self.table.clearSelection()

    def _on_table_row_changed(self, row: int, _col: int, _prev_row: int, _prev_col: int):
        """表格行被选中 → 高亮图片上的对应框"""
        if row >= 0:
            self.image_preview.highlight_box(row)
        else:
            self.image_preview.clear_highlight()

    # ==================== 剪贴板粘贴 ====================

    def _paste_from_clipboard(self):
        clipboard = QApplication.clipboard()
        mime = clipboard.mimeData()

        if mime.hasImage():
            image = clipboard.image()
            if image.isNull():
                QMessageBox.warning(self, "提示", "剪贴板中没有有效图片")
                return
            # 保存到临时文件
            import tempfile
            tmp = tempfile.NamedTemporaryFile(suffix=".png", delete=False)
            tmp.close()
            image.save(tmp.name, "PNG")
            self._load_image(tmp.name)
        elif mime.hasUrls():
            # 剪贴板中有文件路径
            urls = mime.urls()
            path = urls[0].toLocalFile()
            if os.path.isfile(path):
                self._load_image(path)
            else:
                QMessageBox.warning(self, "提示", "剪贴板中没有有效的图片文件")
        else:
            QMessageBox.warning(
                self, "提示",
                "剪贴板中没有图片\n（请先截图或复制图片到剪贴板）"
            )

    def keyPressEvent(self, event):
        if event.modifiers() == Qt.ControlModifier and event.key() == Qt.Key_V:
            self._paste_from_clipboard()
        else:
            super().keyPressEvent(event)

    # ==================== 事件处理 ====================

    def _on_config_change(self, key, value):
        self.config[key] = value
        if key == "deepseek_api_key":
            self.translator.api_key = value
        elif key == "deepseek_base_url":
            self.translator.base_url = value

    def _save_config_to_file(self):
        self.config["ocr_cloud_token"] = self.input_token.text()
        save_config(self.config)
        QMessageBox.information(self, "配置", "配置已保存到文件")

    def _apply_config(self):
        api_key = get_env_api_key() or self.config.get("deepseek_api_key", "")
        if api_key and not self.input_api_key.text():
            self.input_api_key.setText(api_key)
        token = self.config.get("ocr_cloud_token", "") or os.getenv("PADDLEOCR_TOKEN", "")
        if token:
            self.input_token.setText(token)

    def _update_status_bar(self):
        if self.ocr_status == "ready":
            self.status_bar.showMessage(
                "就绪 | OCR: PaddleOCR Cloud | 翻译: DeepSeek V4 Flash | Ctrl+V 粘贴图片"
            )
        elif self.ocr_status == "unconfigured":
            self.status_bar.showMessage(
                "就绪 | 请配置 PaddleOCR Cloud Token | 翻译: DeepSeek V4 Flash"
            )
        else:
            self.status_bar.showMessage("就绪 | OCR: 未就绪")

    def _load_image(self, file_path: str):
        self.image_path = file_path
        self.image_preview.set_image(file_path)
        self.image_preview.set_boxes([])
        self.btn_process.setEnabled(True)
        self.status_bar.showMessage(f"已选择: {os.path.basename(file_path)}")

    def _open_image(self):
        exts = ' '.join('*' + e for e in SUPPORTED_IMAGE_FORMATS)
        file_path, _ = QFileDialog.getOpenFileName(
            self, "选择图片", "", f"图片文件 ({exts})"
        )
        if file_path:
            self._load_image(file_path)

    def _start_processing(self):
        if not self.image_path:
            QMessageBox.warning(self, "提示", "请先选择一张图片")
            return

        token = self.input_token.text() or os.getenv("PADDLEOCR_TOKEN", "")
        if not token:
            QMessageBox.warning(
                self, "提示",
                "请先在设置中配置 PaddleOCR Cloud Token\n"
                "获取地址：https://aistudio.baidu.com/paddleocr/task/setting"
            )
            self.tabs.setCurrentIndex(0)
            return
        self.ocr_client = PaddleOCRCloudClient(token=token)
        self.ocr_client.set_progress_callback(
            lambda state, msg: self.status_bar.showMessage(
                f"[PaddleOCR Cloud] {msg}"
            )
        )

        api_key = self.input_api_key.text() or get_env_api_key()
        if not api_key:
            QMessageBox.warning(self, "提示", "请先设置 DeepSeek API Key")
            self.tabs.setCurrentIndex(0)
            return
        self.translator.api_key = api_key
        self.translator.base_url = self.input_base_url.text() or "https://api.deepseek.com"

        self.renderer.default_font_size = self.spin_font.value()
        self.renderer.max_font_size = self.spin_font.value() + 8

        self.btn_process.setEnabled(False)
        self.btn_open.setEnabled(False)
        self.btn_paste.setEnabled(False)
        self.progress_bar.setVisible(True)
        self.progress_bar.setValue(0)

        self.thread = ProcessingThread(
            self.image_path, self.ocr_client,
            self.translator, self.renderer,
        )
        self.thread.progress.connect(self._on_progress)
        self.thread.step_progress.connect(
            lambda cur, total: self.progress_bar.setValue(cur)
        )
        self.thread.finished.connect(self._on_finished)
        self.thread.error.connect(self._on_error)
        self.thread.start()

    def _on_progress(self, msg):
        self.status_bar.showMessage(msg)

    def _on_finished(self, result):
        self.btn_process.setEnabled(True)
        self.btn_open.setEnabled(True)
        self.btn_paste.setEnabled(True)
        self.btn_save_text.setEnabled(True)
        self.progress_bar.setVisible(False)
        self.status_bar.showMessage("处理完成！鼠标悬停图片文字框可查看对应关系")

        self.ocr_results = result['ocr_results']
        self.translations = result['translations']
        self.canvas = result['canvas']

        # 更新图片上的文字框
        boxes = [item['bbox'] for item in self.ocr_results]
        self.image_preview.set_boxes(boxes)

        self._update_table()

    def _on_error(self, msg):
        self.btn_process.setEnabled(True)
        self.btn_open.setEnabled(True)
        self.btn_paste.setEnabled(True)
        self.progress_bar.setVisible(False)
        self.status_bar.showMessage(f"处理失败: {msg}")
        QMessageBox.critical(self, "处理失败", msg)

    def _update_table(self):
        self.table.setRowCount(len(self.ocr_results))
        for i, (item, trans) in enumerate(
            zip(self.ocr_results, self.translations)
        ):
            seq = QTableWidgetItem(str(i + 1))
            seq.setTextAlignment(Qt.AlignCenter)
            self.table.setItem(i, 0, seq)
            self.table.setItem(i, 1, QTableWidgetItem(item['text']))
            self.table.setItem(i, 2, QTableWidgetItem(trans))

    def _export_text(self):
        if not self.ocr_results:
            return
        file_path, _ = QFileDialog.getSaveFileName(
            self, "导出识别结果", "ocr_results.txt",
            "文本文件 (*.txt)"
        )
        if not file_path:
            return

        with open(file_path, "w", encoding="utf-8") as f:
            f.write("原文：\n")
            for item in self.ocr_results:
                text = item['text']
                f.write(f"{text}\n\n")

            f.write("翻译：\n")
            for trans in self.translations:
                text = trans.replace('\\n', '\n')
                f.write(f"{text}\n\n")

        self.status_bar.showMessage(f"已导出: {file_path}")


def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setFont(QFont("Microsoft YaHei", 10))

    window = MainWindow()
    window.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
