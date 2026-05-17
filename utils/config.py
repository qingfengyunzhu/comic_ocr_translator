import os
import json
from pathlib import Path

CONFIG_FILE = Path.home() / ".comic_ocr_translator_config.json"

DEFAULT_CONFIG = {
    "deepseek_api_key": "",
    "deepseek_base_url": "https://api.deepseek.com",
    "translation_model": "deepseek-v4-flash",
    "ocr_cloud_token": "",
    "clahe_clip_limit": 2.0,
    "binarize_block_size": 11,
    "font_path": "",
    "default_font_size": 20,
    "max_font_size": 32,
    "canvas_bg_color": "#FFFFFF",
    "output_dir": "",
}


def load_config() -> dict:
    """加载配置文件，不存在则使用默认值"""
    if CONFIG_FILE.exists():
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                saved = json.load(f)
            config = DEFAULT_CONFIG.copy()
            config.update(saved)
            return config
        except (json.JSONDecodeError, IOError):
            pass
    return DEFAULT_CONFIG.copy()


def save_config(config: dict) -> None:
    """保存配置到文件"""
    CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(config, f, ensure_ascii=False, indent=2)


def get_env_api_key() -> str:
    """从环境变量或 .env 文件获取 API Key"""
    try:
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:
        pass
    return os.getenv("DEEPSEEK_API_KEY", "")
