"""历史记录管理：存储一周内的 OCR 识别结果"""

import json
import os
import time
from datetime import datetime, timedelta
from pathlib import Path

HISTORY_FILE = Path.home() / ".comic_ocr_translator_history.json"
MAX_AGE_DAYS = 7


def load_history() -> list[dict]:
    """加载历史记录"""
    if not HISTORY_FILE.exists():
        return []
    try:
        with open(HISTORY_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        # 清理过期记录
        cutoff = (datetime.now() - timedelta(days=MAX_AGE_DAYS)).timestamp()
        data = [d for d in data if d.get("timestamp", 0) > cutoff]
        return data
    except (json.JSONDecodeError, IOError):
        return []


def save_history(entries: list[dict]) -> None:
    """保存历史记录"""
    HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(entries, f, ensure_ascii=False, indent=2)


def add_entry(image_path: str, ocr_results: list[dict], translations: list[str]) -> list[dict]:
    """添加一条历史记录，返回更新后的列表"""
    history = load_history()
    entry = {
        "timestamp": time.time(),
        "date": datetime.now().strftime("%m/%d %H:%M"),
        "image_path": image_path,
        "image_name": os.path.basename(image_path),
        "ocr_results": ocr_results,
        "translations": translations,
    }
    # 插入到最前面
    history.insert(0, entry)
    # 去重（同路径只保留最新）
    seen = set()
    deduped = []
    for h in history:
        key = h["image_path"]
        if key not in seen:
            seen.add(key)
            deduped.append(h)
    # 限制数量
    deduped = deduped[:100]
    save_history(deduped)
    return deduped
