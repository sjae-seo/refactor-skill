# 리팩터 검사기 — 쪼갠 뒤 생기는 일 (명세)

파일을 쪼갠 직후 생기기 쉬운 문제를 `refactor_check.py`(TypeScript)가 잡는 검사들이다. 기준값은 코드에 박지 않고 `refactor-targets.tsv` 또는 `refactor-fast.tsv`에 둔다.

## 쪼갬 쪽

| 검사 | 결과 | 계산 |
|---|---|---|
| 새로 생긴 안 쓰는 파일(진입점에서 닿지 않음) | 실패 | 의존 그래프의 dead, 직전 판과 비교 |
| 새 import 고리 | 실패 | 의존 그래프의 cycles, 직전 판과 비교 |
| 작은 새 파일 여럿(예: <500토큰) | 경고 "합칠 수 있는지" | 새 파일 중 작은 것의 개수 |
| 원래 내부 함수에 새 export | 경고 | 바뀐 파일에서 export 안 되던 이름이 새 파일에서 export됨 |
| 같이 바뀌는 비율이 높은 두 파일을 갈라놓음 | 경고 | 최근 90일 git에서 같은 커밋에 함께 고쳐진 비율 |
| 다시 내보내기만 하는 새 파일(`export … from`뿐, 자기 코드 없음) | 경고 | 그래프의 `facade`를 BASE와 비교: HEAD에서 새로 생겼거나 BASE에서는 코드가 있던 파일. 의도한 것(이전 중 다리·공개 입구)은 파일에 `// refactor-check: keep re-export` 줄을 두면 경고 대신 "남김" 정보 줄로 나온다 |

## 합칠 후보 (보고만)

조건: 작은 파일(<700토큰)을 쓰는 곳이 한 파일뿐이고, 둘이 같은 기능 묶음이며, 합쳐도 ≤1,500토큰.

빼는 경우:
- 합친 크기 1,500 초과
- 작은 쪽을 시험이 직접 import하거나 vi.mock
- 다시 내보내기 창구(facade) 뒤
- 무거운 외부 라이브러리를 가져옴
- lazy() 경계
- 종류가 다름(.tsx 화면 부품 vs .ts 로직·훅)
- 합치면 import 고리가 생김

"같은 일을 하나"는 기계로 판단하지 않는다. 후보 목록만 낸다.

## 사용과 구현

`refactor-run refactor_check <BASE> <HEAD> --repo <레포> [--scope REGEX] [--skip-types]`가 위 검사를 낸다(코드: `refactor_check/split_checks.py`, `graph.mjs`, `decls.mjs`). 기준값은 `refactor-fast.tsv`(split_*, cochange_*, merge_*, feature_* 줄). 닿지 않는 파일·고리는 `refactor_score.py`의 `scc`·`new_cycles`를 그대로 쓴다. 시험: `refactor_check/selftest.py`(검사마다 작은 픽스처).

구현에서 정한 것(명세가 열어 둔 곳):
- "걸러내기 전 쌍" = 작은 파일(<700) + 쓰는 파일 하나 + 같은 기능 묶음 + 합친 크기 ≤ `limit_tokens`. 합친 ≤1,500은 걸러내는 조건으로 따로 적용한다.
- "같은 기능 묶음" = 가져오기 그래프를 모듈성 행렬(Newman 고유벡터) 재귀 분해로 나눈 것. 화면(group_by owners 파일이 가져오는 파일)과 30곳 이상이 가져오는 파일은 뺀다. 레포 전체로 돌리면 다른 기능의 쌍이 섞이므로 한 기능만 볼 때는 `--scope`로 좁힌다.
- "새 export" = BASE의 바뀐 파일에서 export 안 된 최상위 함수·변수·클래스·타입·인터페이스·enum이 HEAD의 새 파일(또는 그 파일 자신)에서 export됨.
- "같이 바뀌는 쌍을 갈라놓음" = 쪼개진 파일(M, 새 파일을 가져옴)을 BASE에서 직접 import했던 파일 중, 최근 90일 같은 커밋 비율(함께 ÷ 둘 중 하나)이 ≥0.5이고 함께 ≥3번인 것이 HEAD에서는 그 파일을 더 이상 직접 import하지 않음. 픽스처로만 확인했고 실제 범위에서 걸린 적은 없다.
- BASE가 HEAD의 조상이 아니면 첫 줄에 `WARN base:`와 갈라진 지점(merge-base)을 낸다. 기준선이 다르면 바뀐 파일 수가 부풀어 엉뚱한 실패가 섞이기 때문이다.
- `--skip-types` 없이 큰 범위를 돌리면 tsc 두 번이 오래 걸린다(이 검사와 무관한 기존 types 검사의 비용). 새 검사만 볼 때는 `--skip-types`.
