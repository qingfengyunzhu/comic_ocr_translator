# Comic OCR Translator

基于 PaddleOCR 云 API 和 DeepSeek 大模型的日文漫画 OCR 翻译工具。上传手绘日文漫画图片，自动识别文字、翻译为中文，并在空白画布上按原文位置生成嵌字译文。

## 功能特性

- **云端 OCR**：调用 PaddleOCR-VL-1.5 官方 API，每日免费 3000 页，手写日文识别精准
- **LLM 翻译**：DeepSeek V4 Flash 批量翻译，保持口语语气和角色情感
- **交互式预览**：图片上绘制文字框，鼠标悬停查看译文气泡，表格联动高亮
- **缩放平移**：滚轮缩放（0.3x~5x）、拖拽平移、双击还原
- **历史记录**：自动保存一周内的识别结果，点击即可恢复
- **一键导出**：文本文件 + 译文图片自动保存到原图目录
- **剪贴板粘贴**：Ctrl+V 直接从剪贴板粘贴图片

## 技术栈

| 模块 | 技术 |
|------|------|
| OCR | PaddleOCR-VL-1.5 云 API（异步任务模式） |
| 翻译 | DeepSeek V4 Flash（兼容 OpenAI SDK） |
| 图像处理 | Pillow（空白画布生成、文字绘制、自动换行） |
| GUI | PyQt5（低饱和度配色、交互式图片预览） |
| 打包 | PyInstaller（onedir 模式） |

## 项目结构

```
comic_ocr_translator/
├── main.py                 # 程序入口（PyQt5 GUI）
├── ocr_handler.py          # PaddleOCR 云 API 客户端
├── translator.py           # DeepSeek 翻译模块
├── img_builder.py          # 空白画布 + 文本绘制
├── utils/
│   ├── config.py           # 配置文件管理
│   ├── constants.py        # 全局常量
│   ├── history.py          # 历史记录管理
│   └── logger.py           # 日志
├── resources/
│   └── fonts/              # 中文字体
├── requirements.txt        # Python 依赖
├── ComicOCRTranslator.spec # PyInstaller 打包配置
├── 启动.bat                # 一键启动脚本
└── .env.example            # API Key 配置模板
```

## 快速开始

### 1. 安装依赖

```bash
pip install -r requirements.txt
```

### 2. 配置 API Key

```bash
cp .env.example .env
# 编辑 .env，填入：
#   DEEPSEEK_API_KEY=你的 DeepSeek API Key
#   PADDLEOCR_TOKEN=你的 PaddleOCR Token
```

- **DeepSeek API Key**：https://platform.deepseek.com
- **PaddleOCR Token**：https://aistudio.baidu.com/paddleocr/task/setting

### 3. 启动

```bash
python main.py
```

或双击 `启动.bat`。

### 4. 使用

1. 点击「选择图片」或 Ctrl+V 粘贴图片
2. 点击「开始处理」
3. 鼠标悬停图片上的文字框查看译文
4. 点击「导出文本」保存结果

## 打包为 exe

```bash
pip install pyinstaller
pyinstaller ComicOCRTranslator.spec
```

生成的 `dist/ComicOCRTranslator/ComicOCRTranslator.exe` 可直接双击运行。

## 注意事项

- 需要网络连接（OCR 和翻译均为云 API）
- PaddleOCR-VL 对手绘风格强烈的漫画可能识别率较低，对数字/印刷风格效果最佳
- 首次运行时请在设置中配置 API Key，或通过 `.env` 文件自动加载
- API Key 存储在 `~/.comic_ocr_translator_config.json`，不会提交到 Git

## 许可证

MIT License
