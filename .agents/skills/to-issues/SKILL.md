---
name: to-issues
description: Convert approved AI design into repository-scoped Linear PR slices.
---

# To issues

각 child에 Goal, done_when, non_goals, allowed_files, risk_checks, validation_commands, dependency를 기록한다. 한 child는 한 repository에서 독립 merge, test, review, rollback 가능해야 한다. Cross-repo 변경은 repository별 child로 분리하고 공통 wire contract를 양쪽 issue에 동일하게 기록한다.
