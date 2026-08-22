# Git and delivery

- branch와 PR 제목에 Linear child key를 포함한다.
- PR은 child에 `Fixes MAT-child`, parent에 `Refs MAT-parent`를 사용한다.
- 관련 파일만 stage하고 사용자 변경을 섞지 않는다.
- generated cache, model files, local token과 source document를 commit하지 않는다.
- commit·push·PR은 inspect 승인 gate 뒤 수행한다.
