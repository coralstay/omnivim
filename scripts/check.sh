#!/usr/bin/env bash
# ---
# title: check
# description: practice.* 와 expected_* 를 바이트·diff로 비교해 PASS/FAIL을 판정하는 채점 스크립트
# authors: [coralstay]
# license: AGPL-3.0-only
# status: draft
# created_date: '2026-11-06'
# updated_date: '2026-12-11'
# ---
# [왜] 학습자가 수정한 실습 파일이 정답과 1바이트라도 다른지 빠르게 판정하고, 고정 경로 임시 파일(/tmp/vim_diff.txt) 누수·경합 없이 diff를 출력하기 위해 만든다.
# [동작] 팁 번호·이름·경로를 받아 대상 디렉터리의 practice.* 와 expected_* 를 cmp -s 로 바이트 비교하고, 불일치 시 mktemp 임시 파일에 diff -u 결과를 출력한 뒤 EXIT trap으로 정리한다.
# [확인] tests/test_idempotency_and_properties.py(Hypothesis + unittest)와 bin/check 실실행으로 바이트 일치↔PASS, 1바이트 차이↔FAIL, 임시 파일 무누수를 검증한다.
# [한계] 디렉터리당 첫 번째 practice.* / expected_* 쌍(정렬 기준)만 비교하며, 파일명에 개행 문자가 포함된 경로는 지원하지 않는다.

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
PRACTICE_DIR="$PROJECT_ROOT/practice"

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
BOLD='\033[1m'
NC='\033[0m'

ARG1="${1:-}"

if [ "$ARG1" = "-h" ] || [ "$ARG1" = "--help" ]; then
  echo -e "${BOLD}사용법:${NC} check <tip_number | tip_name | tip_dir> [--help]"
  echo "예시: check 1 또는 check tip01"
  exit 0
fi

if [ -z "$ARG1" ]; then
  echo -e "${BOLD}사용법:${NC} check <tip_number | tip_name | tip_dir> [--help]"
  echo "예시: check 1 또는 check tip01"
  exit 1
fi

INPUT_ARG="$ARG1"
TARGET_DIR=""

resolve_tip_num() {
  local raw="$1"
  local stripped="${raw#"${raw%%[!0]*}"}"
  stripped="${stripped:-0}"
  if [ "${#stripped}" -le 9 ]; then
    local num=$((10#$stripped))  # ---- 1
    local formatted
    formatted=$(printf "tip%02d" "$num")
    find "$PRACTICE_DIR" -type d -name "${formatted}_*" 2>/dev/null | sort | head -n 1
  fi
}

if [ -d "$INPUT_ARG" ]; then  # ---- 2
  TARGET_DIR="$(cd "$INPUT_ARG" && pwd)"
elif [ -d "$PROJECT_ROOT/$INPUT_ARG" ]; then
  TARGET_DIR="$(cd "$PROJECT_ROOT/$INPUT_ARG" && pwd)"
elif [[ "$INPUT_ARG" =~ ^[0-9]+$ ]]; then
  TARGET_DIR="$(resolve_tip_num "$INPUT_ARG")"
elif [[ "$INPUT_ARG" =~ ^[tT][iI][pP]([0-9]+)$ ]]; then
  TARGET_DIR="$(resolve_tip_num "${BASH_REMATCH[1]}")"
else
  TARGET_DIR="$(find "$PRACTICE_DIR" -type d -name "*$INPUT_ARG*" 2>/dev/null | sort | head -n 1)"
fi

if [ -z "$TARGET_DIR" ] || [ ! -d "$TARGET_DIR" ]; then
  echo -e "${RED}❌ 실습 디렉터리를 찾을 수 없습니다: '${INPUT_ARG}'${NC}"
  exit 1
fi

PRACTICE_FILE=$(find "$TARGET_DIR" -maxdepth 1 -type f -name "practice.*" 2>/dev/null | sort | head -n 1)
EXPECTED_FILE=$(find "$TARGET_DIR" -maxdepth 1 -type f -name "expected_*" 2>/dev/null | sort | head -n 1)

if [ -z "$PRACTICE_FILE" ] || [ -z "$EXPECTED_FILE" ]; then
  echo -e "${RED}❌ 실습 파일 또는 정답 파일이 누락되었습니다: $TARGET_DIR${NC}"
  exit 1
fi

TIP_NAME=$(basename "$TARGET_DIR")
TIP_NUM=$(printf '%s\n' "$TIP_NAME" | sed -E 's/^tip0*([0-9]+).*/\1/')
echo -e "${CYAN}🔍 ${TIP_NAME} 채점 진행 중...${NC}"

if cmp -s "$PRACTICE_FILE" "$EXPECTED_FILE"; then  # ---- 3
  echo -e "${GREEN}${BOLD}🎉 [PASS] 축하합니다! 완벽하게 실습 미션을 성공했습니다!${NC}"
  echo -e "${GREEN}✓ 파일 내용이 정답과 100% 일치합니다.${NC}"
  exit 0
else
  TMP_DIFF=$(mktemp "${TMPDIR:-/tmp}/omnivim_diff.XXXXXX")
  trap 'rm -f "$TMP_DIFF"' EXIT
  diff -u "$PRACTICE_FILE" "$EXPECTED_FILE" > "$TMP_DIFF" || true
  echo -e "${RED}${BOLD}❌ [FAIL] 아직 정답과 차이가 있습니다.${NC}"
  echo -e "${YELLOW}--- [내 작업 결과 vs 기대 결과 차이] ---${NC}"
  cat "$TMP_DIFF"
  echo -e "${CYAN}------------------------------------------------${NC}"
  echo -e "다시 편집하려면: ${BOLD}./scripts/practice.sh $TIP_NUM${NC}"
  echo -e "처음부터 다시 하려면: ${BOLD}./scripts/reset.sh $TIP_NUM${NC}"
  exit 1  # ---- 4
fi

# ======== 노트 ========
# 1 10# 접두로 8진수 해석 방지
#   설명: tip08 · tip09처럼 앞자리가 0인 번호를 bash가 8진수로 읽어 오류를 내지 않게 10진수로 못박고, 9자리 초과 숫자는 정수 오버플로를 막기 위해 무시한다.
#   개념: 8진수 함정
# 2 입력 해석 순서
#   설명: 인자를 디렉터리 경로, 저장소 기준 경로, 팁 번호, tipNN 이름, 이름 부분 일치 순으로 해석한다. practice.sh · reset.sh도 같은 해석 규칙을 쓰므로 바꿀 때는 셋을 함께 고친다.
#   관련: scripts/practice.sh, scripts/reset.sh
# 3 바이트 일치 채점과 임시 diff 정리
#   설명: cmp -s 로 바이트 단위 동일 여부를 먼저 판정하고(개행·CRLF·바이너리 차이 포함), 불일치 시에만 mktemp 임시 파일에 diff -u 결과를 기록한 뒤 EXIT trap으로 반드시 삭제한다.
#   관련: scripts/omnivim_ai.py (같은 바이트 판정의 파이썬 버전)
#   개념: 종료 코드
# 4 FAIL은 종료 코드 1
#   설명: audit_all.py가 초기 상태의 check.sh가 1을 돌려주는지를 확인한다. 종료 코드를 바꾸면 감사가 깨진다.
#   관련: scripts/audit_all.py
