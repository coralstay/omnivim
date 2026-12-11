#!/usr/bin/env bash
# ---
# title: reset
# description: 실습 파일을 편집 전 원본 상태로 되돌리는 초기화 도구
# authors: [coralstay]
# license: AGPL-3.0-only
# status: draft
# created_date: '2026-11-06'
# updated_date: '2026-12-11'
# ---
# [왜] 학습자가 실습 파일을 망가뜨렸거나 반복 연습할 때 .original_* 백업으로부터 바이트 단위로 동일하게 즉시 원복하기 위해 만든다.
# [동작] --all 또는 팁 번호·이름·경로를 받아 .original_* 백업을 찾아 cp -f 로 접두사를 뗀 원본 파일명으로 덮어쓴다.
# [확인] tests/test_idempotency_and_properties.py와 bin/reset 2회 연속 실행으로 임의 변형·읽기전용 파일 포함 1회/2회 100% 바이트 일치를 검증한다.
# [한계] .original_* 백업 자체가 삭제되었거나 변조된 경우 복구할 수 없으며, 이 경우 scripts/generate_practice.py --force 로 재생성해야 한다.

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
PRACTICE_DIR="$PROJECT_ROOT/practice"

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BOLD='\033[1m'
NC='\033[0m'

ARG1="${1:-}"

if [ "$ARG1" = "-h" ] || [ "$ARG1" = "--help" ]; then
  echo -e "${BOLD}사용법:${NC} reset <tip_number | tip_name | tip_dir> | --all [--help]"
  echo "예시: reset 1 또는 reset tip01"
  echo "전체 초기화: reset --all"
  exit 0
fi

if [ "$ARG1" = "--all" ]; then
  echo -e "${YELLOW}🔄 전체 실습 파일을 최초 상태로 초기화합니다...${NC}"
  while IFS= read -r -d '' backup; do  # ---- 1
    dir=$(dirname "$backup")
    base=$(basename "$backup")
    orig_name="${base#.original_}"
    cp -f "$backup" "$dir/$orig_name"
  done < <(find "$PRACTICE_DIR" -type f -name ".original_*" -print0)
  echo -e "${GREEN}✅ 전체 실습 파일 복구 완료!${NC}"
  exit 0
fi

if [ -z "$ARG1" ]; then
  echo -e "${BOLD}사용법:${NC} reset <tip_number | tip_name | tip_dir> | --all [--help]"
  echo "예시: reset 1 또는 reset tip01"
  echo "전체 초기화: reset --all"
  exit 1
fi

INPUT_ARG="$ARG1"
TARGET_DIR=""

resolve_tip_num() {
  local raw="$1"
  local stripped="${raw#"${raw%%[!0]*}"}"
  stripped="${stripped:-0}"
  if [ "${#stripped}" -le 9 ]; then
    local num=$((10#$stripped))  # ---- 2
    local formatted
    formatted=$(printf "tip%02d" "$num")
    find "$PRACTICE_DIR" -type d -name "${formatted}_*" 2>/dev/null | sort | head -n 1
  fi
}

if [ -d "$INPUT_ARG" ]; then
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

BACKUP_FILE=$(find "$TARGET_DIR" -maxdepth 1 -type f -name ".original_*" 2>/dev/null | sort | head -n 1)  # ---- 3

if [ -z "$BACKUP_FILE" ]; then
  echo -e "${RED}❌ 원본 백업 파일이 없습니다. generate_practice.py를 다시 실행하세요.${NC}"
  exit 1
fi

TIP_NAME=$(basename "$TARGET_DIR")
BACKUP_BASE=$(basename "$BACKUP_FILE")
TARGET_FILE="$TARGET_DIR/${BACKUP_BASE#.original_}"
cp -f "$BACKUP_FILE" "$TARGET_FILE"  # ---- 4
echo -e "${GREEN}✅ ${TIP_NAME} 실습 파일이 최초 원본 상태로 복구되었습니다:${NC} $TARGET_FILE"

# ======== 노트 ========
# 1 --all은 백업 전체를 복사
#   설명: 모든 .original_* 를 NUL 구분(-print0)으로 찾아 접두사를 뗀 이름으로 강제 복사(cp -f)한다. 공백·특수문자 경로와 읽기전용 대상을 안전하게 처리하며, 학습자 진행 상황이 사라지는 파괴적 동작이다.
#   관련: scripts/generate_practice.py (백업을 만드는 쪽)
#   개념: 파괴적 동작
# 2 10# 접두
#   설명: check.sh와 같은 8진수 방지 및 9자리 초과 숫자 오버플로 방지다.
#   관련: scripts/check.sh
# 3 백업이 단일 근거
#   설명: 복원의 원본은 .original_* 파일 하나뿐이다. 없으면 generate_practice.py를 다시 돌리라고 안내한다.
#   관련: scripts/generate_practice.py
# 4 덮어쓰기 복원
#   설명: 현재 실습 파일 내용은 확인 없이 cp -f 로 원본과 바이트 단위로 동일하게 대체된다.
