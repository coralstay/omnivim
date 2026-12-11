#!/usr/bin/env bash
# ---
# title: install
# description: Vim, Neovim, JetBrains, VS Code 설정을 한 번에 설치하는 macOS/Linux용 마스터 설치 스크립트
# authors: [coralstay]
# license: AGPL-3.0-only
# status: draft
# created_date: '2026-11-06'
# updated_date: '2026-12-11'
# ---
# [왜] Vim · Neovim · JetBrains · VS Code 단축키 설정과 144개 실습 스캐폴드를 1회 실행으로 일괄 배포하되, 반복 실행 시 불필요한 빈 백업이나 중복 백업을 만들지 않는 멱등 설치를 보장하기 위해 만든다.
# [동작] OS를 감지해 configs/ 파일을 대상 경로와 cmp -s 로 비교하고, 내용이 다를 때만 기존 파일을 지연 백업한 뒤 복사하며, 실습 스캐폴드와 verify_all.sh 검증을 이어 실행한다.
# [확인] 격리된 HOME 환경(공백·유니코드 경로 및 기존 사용자 설정 포함)에서 2회 연속 실행해 종료코드 0과 파일 트리 100% 동일(f(f(x)) == f(x))을 tests/test_idempotency_and_properties.py로 검증한다.
# [한계] VS Code 확장은 code CLI가 PATH에 있을 때만 설치를 시도하며, JetBrains IDE 설정은 이미 생성된 제품 설정 디렉터리만 자동 탐지한다.

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONFIGS_DIR="$SCRIPT_DIR/configs"
BACKUP_DIR="$HOME/.vim_ide_backups/$(date +%Y%m%d_%H%M%S)"  # ---- 1

# Colors
GREEN='\033[0;32m'
BLUE='\033[0;34m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
BOLD='\033[1m'
NC='\033[0m'

echo -e "${CYAN}${BOLD}"
echo "======================================================================"
echo "   🥋 Practical Vim & Unified Cross-IDE Master Installer"
echo "======================================================================"
echo -e "${NC}"

# 1. OS Detection
OS_TYPE="$(uname -s)"
echo -e "${BLUE}📌 운영체제 감지:${NC} $OS_TYPE"

deploy_file() {  # ---- 2
  local src="$1"
  local dst="$2"
  if [ -f "$dst" ] && cmp -s "$src" "$dst"; then
    return 0
  fi
  if [ -f "$dst" ] || [ -d "$dst" ]; then
    mkdir -p "$BACKUP_DIR"
    echo -e "  ${YELLOW}↳ 백업 중:${NC} $dst ➔ $BACKUP_DIR/"
    cp -R "$dst" "$BACKUP_DIR/"
  fi
  cp "$src" "$dst"
}

copy_if_changed() {
  local src="$1"
  local dst="$2"
  if [ -f "$dst" ] && cmp -s "$src" "$dst"; then
    return 0
  fi
  cp "$src" "$dst"
}

# ------------------------------------------------------------------------------
# 2. Deploy Practical Vim Core (~/practical-vim/)
# ------------------------------------------------------------------------------
echo -e "\n${BOLD}[1/6] Practical Vim 공통 코어 설정 배포...${NC}"
mkdir -p "$HOME/practical-vim"
deploy_file "$CONFIGS_DIR/practical_vim/vimrc_practical.vim" "$HOME/practical-vim/vimrc_practical.vim"
echo -e "${GREEN}✓ ~/practical-vim/vimrc_practical.vim 배포 완료${NC}"

# ------------------------------------------------------------------------------
# 3. Deploy IdeaVim (~/.ideavimrc)
# ------------------------------------------------------------------------------
echo -e "\n${BOLD}[2/6] IdeaVim 설정 배포...${NC}"
deploy_file "$CONFIGS_DIR/ideavim/.ideavimrc" "$HOME/.ideavimrc"
echo -e "${GREEN}✓ ~/.ideavimrc 배포 완료 (모든 JetBrains IDE 공유)${NC}"

# ------------------------------------------------------------------------------
# 4. Deploy JetBrains Unified Keymaps to ALL Products
# ------------------------------------------------------------------------------
echo -e "\n${BOLD}[3/6] JetBrains 제품군 단축키 일괄 적용 중...${NC}"
JB_DIRS=()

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
        CLion*|IntelliJ*|PyCharm*|DataGrip*|WebStorm*|GoLand*|RustRover*|Rider*|AndroidStudio*|DataSpell*|Aqua*|RubyMine*|PhpStorm*|Fleet*)  # ---- 3
          JB_DIRS+=("$p")
          ;;
      esac
    fi
  done
fi

if [ ${#JB_DIRS[@]} -gt 0 ]; then
  for ide_dir in "${JB_DIRS[@]}"; do
    ide_name=$(basename "$ide_dir")
    keymaps_dir="$ide_dir/keymaps"
    options_dir="$ide_dir/options/mac"
    if [ "$OS_TYPE" != "Darwin" ]; then  # ---- 4
      options_dir="$ide_dir/options"
    fi

    mkdir -p "$keymaps_dir" "$options_dir"
    copy_if_changed "$CONFIGS_DIR/jetbrains/Unified-Master-Keymap.xml" "$keymaps_dir/Unified-Master-Keymap.xml"
    copy_if_changed "$CONFIGS_DIR/jetbrains/keymap.xml" "$options_dir/keymap.xml"
    echo -e "${GREEN}  ✓ $ide_name${NC} ➔ 'Unified Master Keymap' 활성화 완료"
  done
else
  echo -e "${YELLOW}  ℹ 감지된 JetBrains 설정 디렉터리가 없습니다. ($JB_BASE)${NC}"
fi

# ------------------------------------------------------------------------------
# 5. Deploy VS Code Configurations
# ------------------------------------------------------------------------------
echo -e "\n${BOLD}[4/6] Visual Studio Code 설정 및 단축키 배포...${NC}"
if [ "$OS_TYPE" = "Darwin" ]; then
  VSCODE_USER_DIR="$HOME/Library/Application Support/Code/User"
else
  VSCODE_USER_DIR="$HOME/.config/Code/User"
fi

mkdir -p "$VSCODE_USER_DIR"
deploy_file "$CONFIGS_DIR/vscode/settings.json" "$VSCODE_USER_DIR/settings.json"
deploy_file "$CONFIGS_DIR/vscode/keybindings.json" "$VSCODE_USER_DIR/keybindings.json"
echo -e "${GREEN}✓ VS Code settings.json 및 keybindings.json (JetBrains 패리티) 배포 완료${NC}"

if command -v code >/dev/null 2>&1; then
  if ! code --list-extensions | grep -q "vscodevim.vim"; then
    echo -e "${BLUE}  ↳ VSCodeVim 확장 설치 중...${NC}"
    code --install-extension vscodevim.vim || true  # ---- 5
  fi
fi

# ------------------------------------------------------------------------------
# 6. Deploy CLI Vim & Neovim Configurations
# ------------------------------------------------------------------------------
echo -e "\n${BOLD}[5/6] 터미널 Vim & Neovim 설정 배포...${NC}"
deploy_file "$CONFIGS_DIR/vim/.vimrc" "$HOME/.vimrc"
echo -e "${GREEN}✓ ~/.vimrc 배포 완료${NC}"

NVIM_CONFIG_DIR="$HOME/.config/nvim/lua/config"
mkdir -p "$NVIM_CONFIG_DIR"
deploy_file "$CONFIGS_DIR/nvim/keymaps.lua" "$NVIM_CONFIG_DIR/keymaps.lua"
echo -e "${GREEN}✓ ~/.config/nvim/lua/config/keymaps.lua 배포 완료${NC}"

# ------------------------------------------------------------------------------
# 7. Set Permissions & Generate All 144 Practice Exercises
# ------------------------------------------------------------------------------
echo -e "\n${BOLD}[6/6] 스크립트 실행 권한 부여 및 실습 환경 스캐폴딩...${NC}"
chmod +x "$SCRIPT_DIR"/bin/* "$SCRIPT_DIR"/scripts/*.sh "$SCRIPT_DIR"/scripts/*.py "$SCRIPT_DIR"/*.sh 2>/dev/null || true  # ---- 6
if [ -f "$SCRIPT_DIR/scripts/generate_practice.py" ]; then
  python3 "$SCRIPT_DIR/scripts/generate_practice.py"
fi

echo -e "\n${CYAN}======================================================================${NC}"
echo -e "${GREEN}${BOLD}🎉 모든 편집기 설정 및 실습 환경 구축이 성공적으로 완료되었습니다!${NC}"
echo -e "${CYAN}======================================================================${NC}"

# Run verification script
if [ -f "$SCRIPT_DIR/verify_all.sh" ]; then
  bash "$SCRIPT_DIR/verify_all.sh"  # ---- 7
fi

# ======== 노트 ========
# 1 변경 파일이 있을 때만 만드는 백업 폴더
#   설명: 시각이 붙은 디렉터리에 덮어쓰기 전 기존 원본을 모은다. 실제로 내용이 다른 파일이 있을 때만 지연 생성해 재실행 시 빈 폴더·중복 백업이 쌓이지 않는다.
# 2 멱등 비교 후 지연 백업·배포
#   설명: 대상 파일이 이미 소스와 바이트 단위(cmp -s)로 같으면 백업과 덮어쓰기를 건너뛴다. 내용이 다를 때만 BACKUP_DIR로 복사한 뒤 새 설정을 배포한다.
#   개념: 멱등 배포(idempotent deploy)
# 3 JetBrains 제품 폴더만 선별
#   설명: JetBrains 설정 폴더에는 IDE 말고도 폴더가 섞여 있다. CLion · IntelliJ · PyCharm · DataGrip · WebStorm · DataSpell 등 제품 이름으로 시작하는 폴더만 대상이다. verify_all.sh가 같은 목록을 복제해 쓴다.
#   관련: verify_all.sh, scripts/audit_all.py
# 4 Linux는 options 폴더 구조가 다르다
#   설명: macOS는 options/mac 아래에, 그 밖에서는 options 바로 아래에 keymap.xml을 둔다.
#   관련: configs/jetbrains/keymap.xml
# 5 확장 설치 실패는 무시
#   설명: set -e 아래에서 네트워크나 마켓 오류로 설치가 실패해도 전체 설치가 멈추지 않도록 || true를 둔다.
# 6 실행 권한 일괄 부여
#   설명: bin, scripts, 루트 스크립트에 chmod +x를 건다. git 체크아웃에서 권한이 빠진 경우를 대비하며 실패해도 무시한다. audit_all.py가 이 권한을 검사한다.
#   관련: scripts/audit_all.py
# 7 설치 직후 자가 검증
#   설명: 설치가 끝나면 verify_all.sh를 이어서 돌려 결과를 바로 보여 준다.
#   관련: verify_all.sh
