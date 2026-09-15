from __future__ import annotations


def download_models() -> None:
    """GPU 없는 이미지 빌더에서 한국어 PP-OCRv5 모델을 CPU로 준비한다."""
    from paddleocr import PaddleOCR

    # 배포 provider의 GPU 필수 load를 호출하지 않으며 실제 사용자 입력을 사용하지 않는다.
    PaddleOCR(
        lang="korean",
        ocr_version="PP-OCRv5",
        device="cpu",
        use_doc_orientation_classify=True,
        use_doc_unwarping=False,
        use_textline_orientation=True,
    )


if __name__ == "__main__":
    download_models()
