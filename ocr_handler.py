import json
import time

import requests

from utils.logger import get_logger

logger = get_logger()

# PaddleOCR 异步任务 API 固定地址
PADDLEOCR_JOB_URL = "https://paddleocr.aistudio-app.com/api/v2/ocr/jobs"
PADDLEOCR_DEFAULT_MODEL = "PaddleOCR-VL-1.5"


class PaddleOCRCloudClient:
    """PaddleOCR 官方云 API 客户端（推荐方案）—— 异步任务模式

    1. POST 上传图片，获取 jobId
    2. 轮询 GET 直到 state=done
    3. 下载 JSONL 结果并解析

    免费额度：每模型每日 3,000 页。
    获取 Token：https://aistudio.baidu.com/paddleocr/task/setting
    """

    def __init__(
        self,
        token: str = "",
        model: str = PADDLEOCR_DEFAULT_MODEL,
        poll_interval: float = 3.0,
        max_wait: float = 300.0,
    ):
        self.token = token
        self.model = model
        self.poll_interval = poll_interval
        self.max_wait = max_wait
        self._progress_callback = None

    def set_progress_callback(self, callback):
        """设置进度回调 callback(state, msg)"""
        self._progress_callback = callback

    def _emit_progress(self, state: str, msg: str):
        if self._progress_callback:
            self._progress_callback(state, msg)
        logger.info("[PaddleOCR Cloud] %s: %s", state, msg)

    def recognize(self, image_path: str) -> list[dict]:
        """
        调用 PaddleOCR 云 API 识别图片（异步任务）。

        Returns:
            [{'text': str, 'bbox': (x1,y1,x2,y2), 'confidence': float,
              'position': str, 'type': str, 'block_order': int}, ...]
        """
        if not self.token:
            raise ValueError("请先配置 PaddleOCR Token")

        # === Step 1: 提交任务 ===
        job_id = self._submit_job(image_path)

        # === Step 2: 轮询等待完成 ===
        jsonl_url = self._poll_job(job_id)

        # === Step 3: 下载并解析结果 ===
        return self._download_and_parse(jsonl_url)

    def _submit_job(self, image_path: str) -> str:
        """上传图片，提交 OCR 任务"""
        headers = {"Authorization": f"bearer {self.token}"}

        data = {
            "model": self.model,
            "optionalPayload": json.dumps({
                "useDocOrientationClassify": False,
                "useDocUnwarping": False,
                "useChartRecognition": False,
            }),
        }

        self._emit_progress("submitting", "正在上传图片并提交 OCR 任务...")

        with open(image_path, "rb") as f:
            files = {"file": f}
            resp = requests.post(
                PADDLEOCR_JOB_URL,
                headers=headers,
                data=data,
                files=files,
                timeout=60,
            )
        resp.raise_for_status()

        body = resp.json()
        job_id = body["data"]["jobId"]
        self._emit_progress("submitted", f"任务已提交，jobId: {job_id}")
        return job_id

    def _poll_job(self, job_id: str) -> str:
        """轮询等待任务完成，返回 JSONL 下载地址"""
        headers = {"Authorization": f"bearer {self.token}"}
        start = time.time()

        while True:
            resp = requests.get(
                f"{PADDLEOCR_JOB_URL}/{job_id}",
                headers=headers,
                timeout=30,
            )
            resp.raise_for_status()
            body = resp.json()
            state = body["data"]["state"]

            if state == "pending":
                self._emit_progress("pending", "任务排队中...")
            elif state == "running":
                try:
                    prog = body["data"]["extractProgress"]
                    self._emit_progress(
                        "running",
                        f"识别中... ({prog['extractedPages']}/{prog['totalPages']} 页)",
                    )
                except KeyError:
                    self._emit_progress("running", "识别中...")
            elif state == "done":
                elapsed = time.time() - start
                try:
                    pages = body["data"]["extractProgress"]["extractedPages"]
                except KeyError:
                    pages = "?"
                self._emit_progress(
                    "done",
                    f"识别完成，{pages} 页，耗时 {elapsed:.0f}s",
                )
                return body["data"]["resultUrl"]["jsonUrl"]
            elif state == "failed":
                error_msg = body.get("data", {}).get("errorMsg", "未知错误")
                raise RuntimeError(f"OCR 任务失败: {error_msg}")

            if time.time() - start > self.max_wait:
                raise TimeoutError(f"OCR 任务超时（{self.max_wait}s）")

            time.sleep(self.poll_interval)

    def _download_and_parse(self, jsonl_url: str) -> list[dict]:
        """下载 JSONL 结果并解析"""
        self._emit_progress("downloading", "正在下载识别结果...")
        resp = requests.get(jsonl_url, timeout=60)
        resp.raise_for_status()

        ocr_data = []
        for line in resp.text.strip().split("\n"):
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            # JSONL 结构: {"result": {"layoutParsingResults": [...]}}
            result = obj.get("result", {})
            if isinstance(result, str):
                continue
            for page in result.get("layoutParsingResults", []):
                pruned = page.get("prunedResult", {})
                blocks = pruned.get("parsing_res_list", [])
                for block in blocks:
                    text = block.get("block_content", "").strip()
                    if not text:
                        continue

                    bbox = block.get("block_bbox", [0, 0, 0, 0])
                    polygon = block.get("block_polygon_points", [])

                    if len(bbox) >= 4:
                        x1, y1 = int(bbox[0]), int(bbox[1])
                        x2, y2 = int(bbox[2]), int(bbox[3])
                    elif polygon:
                        xs = [p[0] for p in polygon]
                        ys = [p[1] for p in polygon]
                        x1, y1 = int(min(xs)), int(min(ys))
                        x2, y2 = int(max(xs)), int(max(ys))
                    else:
                        x1 = y1 = x2 = y2 = 0

                    ocr_data.append({
                        "text": text,
                        "bbox": (x1, y1, x2, y2),
                        "confidence": 1.0,
                        "position": block.get("block_label", ""),
                        "type": block.get("block_label", ""),
                        "block_order": block.get("block_order", 0),
                        "block_id": block.get("block_id", 0),
                    })

        if not ocr_data:
            logger.warning(
                "PaddleOCR 云 API 未检测到文字块。"
                "此图片可能被模型归类为纯图片而跳过了文字识别，"
                "建议尝试本地 PaddleOCR 引擎。"
            )

        logger.info("PaddleOCR 云 API 解析完成：%d 段文字", len(ocr_data))
        return ocr_data
