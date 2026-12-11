#!/usr/bin/env bash
# ---
# title: verify_all
# description: Vim, Neovim, JetBrains, VS Code 설정이 적용되고 유효한지 검증하는 스크립트
# authors: [coralstay]
# license: AGPL-3.0-only
# status: draft
# created_date: '2026-11-06'
# updated_date: '2026-12-11'
# ---
# [왜] install.sh 실행 후 각 IDE 설정과 144개 실습 디렉터리가 실제로 유효하게 적용됐는지 부작용 없이 확인하고, 실패 시 비정상 종료 코드(1)로 CI가 감지할 수 있게 만든다.
# [동작] eval 없이 직접 명령을 실행해 코어 Vim · IdeaVim · JetBrains · VS Code · CLI Vim(-i NONE) · Neovim 설정 파일과 practice/tip* 개수를 점검하고, 실패가 있으면 종료 코드 1을 반환한다.
# [확인] tests/test_idempotency_and_properties.py에서 미설치 HOME(종료 코드 1)과 install.sh 완료 HOME(종료 코드 0, .viminfo 미생성, 2회 연속 동일)을 검증한다.
# [한계] 파일 존재 여부와 Vim 구문 로드만 확인하며, JSON/XML 내부 키바인딩 의미 검증은 scripts/audit_all.py에 위임한다.

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PRACTICE_DIR="$SCRIPT_DIR/practice"

RED='\033[0;31m'
GREEN='\033[0;32m'
CYAN='\033[0;36m'
BOLD='\033[1m'
NC='\033[0m'

echo -e "\n${BOLD}${CYAN}🔍 통합 개발 환경 & 실습 세팅 상태 검증 보고서${NC}"
echo "----------------------------------------------------------------------"

PASS_COUNT=0
FAIL_COUNT=0

check_status() {
  local desc="$1"
  shift
  if "$@" >/dev/null 2>&1; then  # ---- 1
    echo -e "  ${GREEN}✓ [PASS]${NC} $desc"
    PASS_COUNT=$((PASS_COUNT + 1))
  else
    echo -e "  ${RED}✗ [FAIL]${NC} $desc"
    FAIL_COUNT=$((FAIL_COUNT + 1))
  fi
}

# 1. Core Vim
check_status "Practical Vim 코어 (~/practical-vim/vimrc_practical.vim)" \
  test -f "$HOME/practical-vim/vimrc_practical.vim"

# 2. IdeaVim
check_status "IdeaVim 공통 설정 (~/.ideavimrc)" \
  test -f "$HOME/.ideavimrc"

# 3. JetBrains Keymap
OS_TYPE="$(uname -s)"
if [ "$OS_TYPE" = "Darwin" ]; then
  JB_BASE="$HOME/Library/Application Support/JetBrains"
else
  JB_BASE="$HOME/.config/JetBrains"
fi

if [ -d "$JB_BASE" ]; then
  for p in "$JB_BASE"/*; do
    if [ -d "$p" ]; then
      base_name=$(basename "$p")
      case "$base_name" in
        CLion*|IntelliJ*|PyCharm*|DataGrip*|WebStorm*|GoLand*|RustRover*|Rider*|AndroidStudio*|DataSpell*|Aqua*|RubyMine*|PhpStorm*|Fleet*)  # ---- 2
          check_status "JetBrains [$base_name] Unified-Master-Keymap 적용" \
            test -f "$p/keymaps/Unified-Master-Keymap.xml"
          ;;
      esac
    fi
  done
fi

# 4. VS Code
if [ "$OS_TYPE" = "Darwin" ]; then
  VSCODE_USER_DIR="$HOME/Library/Application Support/Code/User"
else
  VSCODE_USER_DIR="$HOME/.config/Code/User"
fi

check_status "VS Code settings.json (Vim & Leader 매핑)" \
  test -f "$VSCODE_USER_DIR/settings.json"

check_status "VS Code keybindings.json (JetBrains 패리티 단축키)" \
  test -f "$VSCODE_USER_DIR/keybindings.json"

# 5. CLI Vim & Neovim
check_status "CLI Vim 설정 (~/.vimrc 구문 검사)" \
  vim -i NONE -u "$HOME/.vimrc" -e -s -c 'q'  # ---- 3

check_status "Neovim 단축키 동기화 (~/.config/nvim/lua/config/keymaps.lua)" \
  test -f "$HOME/.config/nvim/lua/config/keymaps.lua"

# 6. OmniVim 144 Tips Practice Directories
tip_count=$(find "$PRACTICE_DIR" -type d -name "tip*" 2>/dev/null | wc -l | tr -d ' ')
if [ "$tip_count" -ge 144 ]; then  # ---- 4
  echo -e "  ${GREEN}✓ [PASS]${NC} OmniVim 144개 실습 디렉터리 전체 구축 완료 (${tip_count}/144)"
  PASS_COUNT=$((PASS_COUNT + 1))
else
  echo -e "  ${RED}✗ [FAIL]${NC} OmniVim 실습 디렉터리 누락 발생 (${tip_count}/144)"
  FAIL_COUNT=$((FAIL_COUNT + 1))
fi

echo "----------------------------------------------------------------------"
if [ "$FAIL_COUNT" -eq 0 ]; then
  echo -e "${GREEN}${BOLD}🎉 모든 검증 통과! ($PASS_COUNT 개 항목 정상)${NC}"
  echo -e "어떤 편집기(JetBrains 5종, VS Code, Vim, Neovim)에서든 일관된 단축키와 실습을 즐기세요!"
  exit 0
else
  echo -e "${RED}${BOLD}⚠️ 일부 항목 실패 (PASS: $PASS_COUNT, FAIL: $FAIL_COUNT)${NC}"
  echo "실패한 항목은 ./install.sh 를 재실행하여 복구할 수 있습니다."
  exit 1
fi

# ======== 노트 ========
# 1 eval 없는 직접 명령 실행
#   설명: check_status는 설명 뒤의 명령과 인자를 "$@"로 직접 실행하고 출력은 버린다. HOME 경로에 공백이나 따옴표가 들어가도 안전하게 동작한다.
#   개념: 인자 안전 전달
# 2 JetBrains 제품 폴더 선별
#   설명: install.sh와 같은 제품 이름 목록이다. 한쪽만 바꾸면 설치와 검증이 어긋난다.
#   관련: install.sh
# 3 vim -i NONE -e -s로 부작용 없는 구문 검사
#   설명: ~/.vimrc를 읽고 바로 종료하며, -i NONE 으로 ~/.viminfo 생성 부작용을 막는다. 오류가 있으면 종료 코드가 0이 아니다.
#   관련: scripts/audit_all.py
# 4 144 이상이면 통과
#   설명: audit_all.py는 정확히 144를 요구하지만 이 스크립트는 144 이상을 허용한다. 두 기준이 다르다.
#   관련: scripts/audit_all.py
