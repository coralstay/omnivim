#!/usr/bin/env bash
# ---
# title: practice
# description: 선택한 팁의 실습 파일을 원하는 에디터로 여는 대화형 실습 실행기
# authors: [coralstay]
# license: AGPL-3.0-only
# status: draft
# created_date: '2026-11-06'
# updated_date: '2026-12-11'
# ---
# [왜] 144개 실습 파일 경로를 직접 찾지 않고 번호·키워드·fzf 메뉴로 선택한 뒤 선호 에디터(Vim/Neovim/VS Code/JetBrains)를 eval 없이 안전하게 열기 위해 만든다.
# [동작] --help/--list/-i 또는 팁 식별자와 에디터 옵션을 파싱해 실습 디렉터리·파일을 찾고 README 요약을 출력한 뒤 해당 에디터를 직접 실행한다.
# [확인] tests/test_idempotency_and_properties.py와 bin/practice --help/--list/잘못된 옵션·존재하지 않는 팁 실행으로 종료코드와 출력을 검증한다.
# [한계] --idea/--clion/--pycharm 은 macOS open -a 명령에 의존하며, Linux 환경에서는 GUI IDE 자동 실행이 지원되지 않는다.

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
PRACTICE_DIR="$PROJECT_ROOT/practice"

# ANSI Colors
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
BOLD='\033[1m'
NC='\033[0m'

show_usage() {
  local exit_code="${1:-0}"
  echo -e "${BOLD}사용법:${NC} practice [tip_number | -i | --list] [옵션]"
  echo ""
  echo -e "${BOLD}옵션:${NC}"
  echo "  -i, --interactive 대화형 fzf 검색 런처 실행"
  echo "  --vim             CLI Vim으로 열기 (기본값)"
  echo "  --nvim            Neovim으로 열기"
  echo "  --code            Visual Studio Code로 열기"
  echo "  --idea            IntelliJ IDEA로 열기"
  echo "  --clion           CLion으로 열기"
  echo "  --pycharm         PyCharm으로 열기"
  echo "  --list            사용 가능한 전체 팁 목록 표시"
  echo "  --help            이 도움말 표시"
  echo ""
  echo -e "${BOLD}예시:${NC}"
  echo "  practice             # 대화형 TUI 검색 런처 실행 (터미널)"
  echo "  practice -i          # 대화형 TUI 검색 런처 명시적 실행"
  echo "  practice 1           # Tip 1 (The Dot Command) 실습 시작"
  echo "  practice 113 --nvim  # Tip 113 (vim-surround) Neovim으로 실습"
  echo "  practice 87 --code   # Tip 87 (Substitute) VS Code로 실습"
  exit "$exit_code"
}

ARG1="${1:-}"

if [ "$ARG1" = "-h" ] || [ "$ARG1" = "--help" ]; then
  show_usage 0
fi

if [ "$ARG1" = "-i" ] || [ "$ARG1" = "--interactive" ]; then
  shift
  exec python3 "$SCRIPT_DIR/interactive_menu.py" "$@"  # ---- 1
fi

if [ -z "$ARG1" ] && [ -t 0 ]; then  # ---- 2
  exec python3 "$SCRIPT_DIR/interactive_menu.py" "$@"
fi

if [ "$ARG1" = "--list" ] || [ -z "$ARG1" ]; then
  echo -e "${CYAN}${BOLD}📋 Practical Vim 실습 목록:${NC}"
  find "$PRACTICE_DIR" -type d -name "tip*" 2>/dev/null | sort | while IFS= read -r dir; do
    tip_name=$(basename "$dir")
    readme="$dir/README.md"
    if [ -f "$readme" ]; then
      title=$(head -n 1 "$readme" | sed 's/^# //')
      echo -e "  ${YELLOW}$tip_name${NC} : $title"
    fi
  done
  echo ""
  if [ -z "$ARG1" ]; then
    show_usage 0
  fi
  exit 0
fi

INPUT_ARG="$ARG1"
shift || true

# Parse editor option
EDITOR_CMD="vim"
while [ $# -gt 0 ]; do
  case "$1" in
    --vim)     EDITOR_CMD="vim" ;;
    --nvim)    EDITOR_CMD="nvim" ;;
    --code)    EDITOR_CMD="code" ;;
    --idea)    EDITOR_CMD="idea" ;;  # ---- 3
    --clion)   EDITOR_CMD="clion" ;;
    --pycharm) EDITOR_CMD="pycharm" ;;
    *) echo -e "${RED}알 수 없는 옵션: $1${NC}" >&2; show_usage 1 ;;
  esac
  shift
done

resolve_tip_num() {
  local raw="$1"
  local stripped="${raw#"${raw%%[!0]*}"}"
  stripped="${stripped:-0}"
  if [ "${#stripped}" -le 9 ]; then
    local num=$((10#$stripped))  # ---- 4
    local formatted
    formatted=$(printf "tip%02d" "$num")
    find "$PRACTICE_DIR" -type d -name "${formatted}_*" 2>/dev/null | sort | head -n 1
  fi
}

TARGET_DIR=""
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
  echo -e "목록을 보려면: ${YELLOW}$0 --list${NC}"
  exit 1
fi

TIP_NAME=$(basename "$TARGET_DIR")
TIP_NUM=$(printf '%s\n' "$TIP_NAME" | sed -E 's/^tip0*([0-9]+).*/\1/')

README_PATH="$TARGET_DIR/README.md"
PRACTICE_FILE=$(find "$TARGET_DIR" -maxdepth 1 -type f -name "practice.*" 2>/dev/null | sort | head -n 1)

if [ -z "$PRACTICE_FILE" ]; then
  echo -e "${RED}❌ 실습 대상 파일이 없습니다: $TARGET_DIR${NC}"
  exit 1
fi

echo -e "${CYAN}======================================================================${NC}"
if [ -f "$README_PATH" ]; then
  head -n 20 "$README_PATH" | grep -v "^#" | grep -v "^>" | grep -v "^---" | sed '/^$/d' | head -n 8 || true
fi
echo -e "${CYAN}======================================================================${NC}"
echo -e "${GREEN}🎯 실습 파일:${NC} ${BOLD}$(basename "$PRACTICE_FILE")${NC}"
echo -e "${YELLOW}💡 실습 완료 후 채점:${NC} ${BOLD}./scripts/check.sh $TIP_NUM${NC}"
echo -e "${CYAN}======================================================================${NC}"

# Launch editor
case "$EDITOR_CMD" in
  vim)
    vim "$PRACTICE_FILE"
    ;;
  nvim)
    nvim "$PRACTICE_FILE"
    ;;
  code)
    code "$PRACTICE_FILE"
    ;;
  idea)  # ---- 5
    open -a "IntelliJ IDEA" "$PRACTICE_FILE"
    ;;
  clion)
    open -a "CLion" "$PRACTICE_FILE"
    ;;
  pycharm)
    open -a "PyCharm" "$PRACTICE_FILE"
    ;;
esac

# ======== 노트 ========
# 1 -i는 파이썬 런처로 위임
#   설명: exec로 프로세스를 interactive_menu.py에 넘기고 돌아오지 않는다. 남은 인자는 에디터 옵션으로 전달된다.
#   관련: scripts/interactive_menu.py
# 2 인자 없고 TTY면 런처
#   설명: 터미널에서 인자 없이 부르면 fzf 런처를 연다. 파이프나 CI에서는 목록을 출력한다.
#   관련: scripts/interactive_menu.py
# 3 앱 번들은 식별자로 저장
#   설명: JetBrains IDE는 CLI 런처가 없을 수 있어 macOS open -a 로 연다. 문자열 조합 eval 대신 식별자(idea/clion/pycharm)를 case로 분기한다.
# 4 10# 접두
#   설명: check.sh와 같은 8진수 방지 및 9자리 초과 숫자 오버플로 방지다.
#   관련: scripts/check.sh
# 5 eval 없이 open -a 직접 호출
#   설명: 파일 경로에 공백이나 작은따옴표가 들어 있어도 인자 분리·셸 주입이 일어나지 않도록 open -a 를 직접 인자로 호출한다.
#   개념: 인자 안전 전달
