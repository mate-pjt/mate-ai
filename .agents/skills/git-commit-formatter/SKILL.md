---
name: git-commit-formatter
description: Prepare a scoped Conventional Commit and PR title from the actual Mate AI diff.
---

# Git commit formatter

실제 staged diff를 기준으로 `feat`, `fix`, `refactor`, `test`, `docs`, `chore` 중 하나를 선택한다. 제목에 Linear child key를 포함하고, PR에는 `Fixes MAT-child`와 필요 시 `Refs MAT-parent`를 넣는다. 검증하지 않은 내용을 제목이나 본문에 쓰지 않는다.
