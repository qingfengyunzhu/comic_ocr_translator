import os
from abc import ABC, abstractmethod
from utils.logger import get_logger

logger = get_logger()


class BaseTranslator(ABC):
    """翻译接口抽象层"""

    @abstractmethod
    def translate_batch(self, texts: list[str], context: str = "") -> list[str]:
        pass

    @abstractmethod
    def translate_single(self, text: str, context: str = "") -> str:
        pass


class DeepSeekTranslator(BaseTranslator):
    """DeepSeek V4 Flash 翻译引擎"""

    def __init__(
        self,
        api_key: str = "",
        base_url: str = "https://api.deepseek.com",
        model: str = "deepseek-v4-flash",
    ):
        self.api_key = api_key or os.getenv("DEEPSEEK_API_KEY", "")
        self.base_url = base_url or os.getenv(
            "DEEPSEEK_BASE_URL", "https://api.deepseek.com"
        )
        self.model = model
        self._client = None

    @property
    def client(self):
        if self._client is None:
            try:
                from openai import OpenAI
                self._client = OpenAI(
                    api_key=self.api_key,
                    base_url=self.base_url,
                )
            except ImportError:
                raise ImportError(
                    "openai 库未安装，请运行: pip install openai"
                )
        return self._client

    def translate_batch(
        self,
        texts: list[str],
        context: str = "",
        source_lang: str = "日语",
        target_lang: str = "中文",
    ) -> list[str]:
        """批量翻译，一次 API 调用处理多段文本"""
        if not texts:
            return []

        if not self.api_key:
            raise ValueError("DeepSeek API Key 未设置")

        # 用 [N] 标记每条待翻译文本，避免多行内容干扰解析
        numbered_parts = []
        for i, t in enumerate(texts):
            # 将文本中的换行替换为特殊标记，确保 LLM 理解这是同一段的换行
            clean_text = t.replace("\n", "\\n")
            numbered_parts.append(f"[{i+1}] {clean_text}")
        numbered = "\n".join(numbered_parts)

        context_hint = f"\n对话背景：{context}" if context else ""

        try:
            response = self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {
                        "role": "system",
                        "content": (
                            f"你是专业的日漫翻译助手。将以下{source_lang}台词"
                            f"翻译成口语化{target_lang}。"
                            "要求："
                            "保持原文语气和情感（惊讶、疑问、亲昵等）；"
                            "称呼词（君、さん、ちゃん等）根据语境恰当转换；"
                            "原文中的 \\n 表示同一对话框内的换行，"
                            "你也可以在译文中使用 \\n 来对应这些换行；"
                            "原文可能有分行，但必须作为一个完整单位来理解翻译；"
                            "按 [N] 编号一一对应返回译文，"
                            "格式为 '[N] 译文内容'。"
                        ),
                    },
                    {
                        "role": "user",
                        "content": f"请翻译：{context_hint}\n{numbered}",
                    },
                ],
                temperature=0.3,
            )
        except Exception as e:
            logger.error("翻译 API 调用失败: %s", e)
            raise

        result_text = response.choices[0].message.content
        logger.debug("翻译原始返回: %s", result_text)

        # 解析 [N] 格式
        lines = []
        for line in result_text.strip().split("\n"):
            line = line.strip()
            if not line:
                continue
            # 匹配 "[N] 译文" 格式
            if line.startswith("[") and "]" in line:
                bracket_end = line.index("]")
                prefix = line[1:bracket_end].strip()
                if prefix.isdigit():
                    line = line[bracket_end + 1:].strip()
            # 把 \\n 恢复为真正的换行
            line = line.replace("\\n", "\n")
            lines.append(line)

        # 确保返回数量与输入一致
        if len(lines) < len(texts):
            logger.warning(
                "翻译结果数量(%d)少于输入(%d)，使用原文填充",
                len(lines), len(texts),
            )
            lines.extend(texts[len(lines):])
        elif len(lines) > len(texts):
            lines = lines[:len(texts)]

        return lines

    def translate_single(self, text: str, context: str = "") -> str:
        """翻译单段文本"""
        results = self.translate_batch([text], context)
        return results[0] if results else text
