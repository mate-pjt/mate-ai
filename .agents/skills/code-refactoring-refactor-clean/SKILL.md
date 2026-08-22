---
name: code-refactoring-refactor-clean
description: Review changed Python functions for cohesive responsibility and maintainable boundaries.
---

# Refactor clean

변경된 production 함수들을 독립적인 변경 이유로 묶는다. 함수 수나 줄 수가 아니라 입력, 판단, side effect, resource ownership이 함께 변하는지를 기준으로 응집도를 판단한다. 중복 제거가 보안·오류 의미를 숨기지 않는지 확인하고, behavior를 바꾸지 않는 refactor는 focused test로 증명한다.
