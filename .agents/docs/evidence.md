# 화면 증거

AI 서비스 PR도 증거를 남긴다. pstack의 Prove It Works를 Mate AI에서 지키는 방법이다.
화면이 없는 API·모델 변경이 대부분이라 기본은 `mode: unavailable`과 테스트 로그다.

## 증거 고르기

1. **화면·영상이 있으면** `mode: ui`와 PNG·JPEG·MP4·WebM 파일을 `artifacts`에 쓴다. 검사기는 이 형식만 받는다.
2. **API·모델 변경(대부분)은** `mode: unavailable`로 하고 `alternative_validation`에 변경 범위 테스트 명령과 결과 로그를 남긴다. 서비스를 띄워 보낸 실제 요청·응답(`요청 → 상태 코드, 응답 요약`)을 텍스트 로그로 저장해 이 로그에 포함해도 된다. 합성 입력만 쓰고 실제 문서·토큰·presigned URL·OCR 원문·개인정보는 기록하지 않는다.
3. 하네스·문서 변경은 `unavailable`이 기본이다.

## 흐름

1. 증거 파일(화면 캡처 또는 요청·응답이 든 테스트 로그)을 만들고 직접 열어 기대한 결과인지 확인한다.
2. 올릴 파일이 있으면 `.agents/bin/evidence-upload <key> <파일...>`. 출력되는 `경로, sha256, 링크`를 manifest와 댓글에 쓴다. 폴더는 링크가 있는 누구나 볼 수 있으므로 합성 데이터만 올린다.
3. 해당 Plane 이슈에 댓글로 시나리오, 기대 → 실제 결과, 근거를 남긴다. 파일은 첨부하지 않는다.
4. `.agents/local/pr-evidence/<key>.json` manifest(git이 추적하지 않는 폴더)를 commit 직전 상태로 만든다. `.agents/bin/workflow guard commit`이 검사한다.
5. PR 본문 `## 화면 증거`에 링크 또는 화면 미검증 사유를 쓴다.

## 도구 준비 (mate-dev에 한 번, 올릴 파일이 있을 때만)

- `rclone`(`~/.local/bin`)과 Drive remote `mate-evidence:`(scope `drive.file`).

## manifest

```json
{
  "issue": "<key>", "head": "<git HEAD>", "subject_sha256": "<.agents/bin/pr-evidence.py의 subject_digest>",
  "mode": "ui", "environment": "...", "captured_at": "<ISO-8601>", "scenario": "...", "limitations": "...",
  "artifacts": [{"path": "<로컬 절대경로>", "sha256": "...", "url": "<Drive 링크>"}]
}
```

`mode`는 `ui`(이미지·영상 증거가 있음) 또는 `unavailable`이다. `unavailable`이면 `artifacts` 대신 `unavailable_reason`과 `alternative_validation`(command, result, log_path, sha256)을 쓴다.
