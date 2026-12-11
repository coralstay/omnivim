#!/usr/bin/env python3
# ---
# title: omnivim_ai
# description: 헤드리스 Vim 실행, 실습 자동 채점, GUI 자동화를 묶은 AI 에이전트용 CLI·프로그램 엔진
# authors: [coralstay]
# license: AGPL-3.0-only
# status: draft
# created_date: '2026-11-06'
# updated_date: '2026-12-11'
# ---
# [왜] AI 에이전트와 MCP 서버가 144개 실습 팁을 헤드리스 Neovim으로 재현 가능하게 풀이·바이트 채점·원본 복구하고, Neovim 0.12의 python ftplugin 오류와 로그 누수 없이 안정적으로 동작하기 위해 만든다.
# [동작] tips/tip/exec/solve/check/reset/gui/keymaps 서브커맨드와 OmniVimAI 메서드를 제공하며, 실행 전 reset · 격리된 XDG_STATE_HOME · 바이트 단위 비교/복원으로 결정적 결과를 반환한다.
# [확인] tests/test_idempotency_and_properties.py와 임시 복사본 144팁 전수 solve 감사(144/144 통과), bin/omnivim-ai 실실행으로 검증한다.
# [한계] 헤드리스 키 실행은 로컬 nvim 바이너리와 scripts/headless_plugin_shims.lua에 의존하며, gui 서브커맨드는 macOS 접근성 권한이 필요하다.
"""
🥋 OmniVim AI Agent Interface (omnivim_ai.py)
Unified CLI and Programmatic Engine for AI Agents, MCP Servers, and Computer Use.
Supports headless Vim RPC execution, automatic practice grading, and GUI automation.
"""

import argparse
import difflib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

# Add project root to path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

try:
    from data.all_tips import TIPS
except ImportError:
    TIPS = []

try:
    from computer_use import ACTIONS, send_gui_action  # ---- 1
except ImportError:
    ACTIONS = {}

    def send_gui_action(action: str, target_app: str | None = None) -> tuple[bool, str]:
        return False, "computer_use module unavailable"


def _parse_tip_num(tip_id: object) -> int | None:
    if isinstance(tip_id, bool):
        return None
    if isinstance(tip_id, int):
        return tip_id
    if isinstance(tip_id, str):
        cleaned = tip_id.strip().lower().removeprefix("tip")
        if cleaned.isdigit():
            return int(cleaned)
    return None


def _lua_string(value: str) -> str:
    escaped = (
        value.replace("\\", "\\\\")
        .replace("'", "\\'")
        .replace('"', '\\"')
        .replace("\r", "\\r")
        .replace("\n", "\\n")
        .replace("\0", "\\0")
    )
    return f"'{escaped}'"


class OmniVimAI:
    def __init__(self, root: Path = PROJECT_ROOT):
        self.root = root
        self.practice_dir = self.root / "practice"

    def get_tip_data(self, tip_id: int | str | None) -> dict | None:
        """Finds tip metadata from TIPS dataset."""
        num = _parse_tip_num(tip_id)
        if num is None or num <= 0:
            return None
        for t in TIPS:
            if t["tip_num"] == num:
                return t
        return None

    def get_tip_dir(self, tip_num: int | str | None) -> Path | None:
        """Finds the on-disk practice directory for a tip."""
        num = _parse_tip_num(tip_num)
        if num is None or num <= 0:
            return None
        t = self.get_tip_data(num)
        if t and "chapter_id" in t and "tip_id" in t:
            d = self.practice_dir / t["chapter_id"] / t["tip_id"]
            if d.is_dir():
                return d
        pattern = f"tip{num:02d}_*"
        matches = sorted(self.practice_dir.glob(f"*/{pattern}"))
        return matches[0] if matches else None

    def list_tips(self, chapter: str | None = None, keyword: str | None = None) -> list[dict]:
        """Returns list of tips with current completion status."""
        chapter_filter = chapter.lower() if isinstance(chapter, str) and chapter else None
        keyword_filter = keyword.lower() if isinstance(keyword, str) and keyword else None
        results = []
        for t in TIPS:
            if (
                chapter_filter
                and chapter_filter not in t["chapter_id"].lower()
                and chapter_filter not in t["chapter_title"].lower()
            ):
                continue
            if (
                keyword_filter
                and keyword_filter not in t["title"].lower()
                and keyword_filter not in t["concept"].lower()
                and keyword_filter not in t["mission"].lower()
            ):
                continue

            tip_dir = self.get_tip_dir(t["tip_num"])
            passed = False
            if tip_dir and tip_dir.is_dir():
                p_files = sorted(tip_dir.glob("practice.*"))
                e_files = sorted(tip_dir.glob("expected_*"))
                if p_files and e_files:
                    try:
                        passed = p_files[0].read_bytes() == e_files[0].read_bytes()
                    except OSError:
                        passed = False

            results.append(
                {
                    "tip_num": t["tip_num"],
                    "chapter_id": t["chapter_id"],
                    "chapter_title": t["chapter_title"],
                    "title": t["title"],
                    "book_page": t["book_page"],
                    "completed": passed,
                    "practice_file": t["practice_file"],
                    "keys_recommended": "".join(t["keys"]) if isinstance(t["keys"], list) else str(t["keys"]),
                }
            )
        return results

    def inspect_tip(self, tip_num: int | str | None) -> dict:
        """Returns full details of a specific practice tip."""
        t = self.get_tip_data(tip_num)
        if not t:
            return {"error": f"Tip {tip_num} not found"}

        tip_dir = self.get_tip_dir(t["tip_num"])
        p_path = tip_dir / t["practice_file"] if tip_dir else None

        current_content = ""
        is_completed = False
        if p_path and p_path.is_file():
            raw = p_path.read_bytes()
            current_content = raw.decode("utf-8", errors="replace")
            is_completed = raw == t["expected_content"].encode("utf-8")

        return {
            "tip_num": t["tip_num"],
            "chapter_id": t["chapter_id"],
            "chapter_title": t["chapter_title"],
            "title": t["title"],
            "book_page": t["book_page"],
            "concept": t["concept"],
            "mission": t["mission"],
            "recommended_keys": t["keys"],
            "practice_file": t["practice_file"],
            "practice_path": str(p_path) if p_path else None,
            "current_content": current_content,
            "expected_content": t["expected_content"],
            "completed": is_completed,
        }

    def execute_vim_keys(self, target_file: Path | str, keys: str) -> tuple[bool, str]:
        """
        Executes raw Vim keystrokes headlessly against target_file using Neovim Lua API.
        Accurately interprets <Esc>, <CR>, <Space>, <C-v>, <C-a>, operators, and text objects.
        """
        if not isinstance(target_file, (str, Path)) or not str(target_file):
            return False, "Invalid target file path"
        if not isinstance(keys, str):
            return False, "Invalid keystrokes: expected string"

        target_path = Path(target_file).resolve()
        if not target_path.is_file():
            return False, f"File not found: {target_path}"

        # Clean string for lua string literal
        keys_lua = _lua_string(keys)  # ---- 2

        shims_path = (self.root / "scripts" / "headless_plugin_shims.lua").resolve()
        shim_load = f"pcall(dofile, {_lua_string(str(shims_path))})\n" if shims_path.is_file() else ""

        # Neovim nvim_feedkeys Lua call
        lua_code = (  # ---- 3
            f"{shim_load}"
            f"local keys = vim.api.nvim_replace_termcodes({keys_lua}, true, false, true)\n"
            f"vim.api.nvim_feedkeys(keys, 'x', false)\n"
            f"vim.cmd('silent! wa')\n"
            f"vim.cmd('qall!')\n"
        )

        cmd = [  # ---- 4
            "nvim",
            "--clean",
            "--headless",
            "-n",
            "--cmd",
            "let g:loaded_python3_provider = 0",
            str(target_path),
            "-c",
            f"lua {lua_code}",
        ]

        try:
            with tempfile.TemporaryDirectory(prefix="omnivim_nvim_") as tmp_state:
                env = os.environ.copy()
                env["XDG_STATE_HOME"] = tmp_state
                env["NVIM_LOG_FILE"] = os.path.join(tmp_state, "nvim.log")
                res = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    timeout=10,
                    env=env,
                    check=False,
                )  # ---- 5
            if res.returncode == 0:
                return True, target_path.read_bytes().decode("utf-8", errors="replace")
            return False, f"Neovim execution error: {res.stderr}"
        except (OSError, subprocess.SubprocessError) as e:
            return False, f"Subprocess error: {e!s}"

    def check_tip(self, tip_num: int | str | None) -> dict:
        """Grades the current practice file against expected output."""
        t = self.get_tip_data(tip_num)
        if not t:
            return {"passed": False, "error": f"Tip {tip_num} not found"}

        tip_dir = self.get_tip_dir(t["tip_num"])
        if not tip_dir:
            return {"passed": False, "error": f"Directory for tip {tip_num} not found"}

        p_files = sorted(tip_dir.glob("practice.*"))
        e_files = sorted(tip_dir.glob("expected_*"))
        if not p_files or not e_files:
            return {"passed": False, "error": "Missing practice or expected file"}

        p_bytes = p_files[0].read_bytes()
        e_bytes = e_files[0].read_bytes()
        passed = p_bytes == e_bytes  # ---- 6

        diff = ""
        if not passed:
            p_lines = p_bytes.decode("utf-8", errors="replace").splitlines(keepends=True)
            e_lines = e_bytes.decode("utf-8", errors="replace").splitlines(keepends=True)
            diff = "".join(
                difflib.unified_diff(p_lines, e_lines, fromfile=p_files[0].name, tofile=e_files[0].name)
            )
            if not diff:
                diff = f"Binary files {p_files[0].name} and {e_files[0].name} differ\n"

        return {
            "tip_num": t["tip_num"],
            "title": t["title"],
            "passed": passed,
            "diff": diff,
            "practice_file": str(p_files[0]),
        }

    def reset_tip(self, tip_num: int | str | None) -> dict:
        """Restores the practice file from .original backup."""
        tip_dir = self.get_tip_dir(tip_num)
        if not tip_dir:
            return {"success": False, "error": f"Tip {tip_num} not found"}

        b_files = sorted(tip_dir.glob(".original_*"))
        if not b_files:
            return {"success": False, "error": "Original backup file missing"}

        backup = b_files[0]
        orig_name = backup.name.removeprefix(".original_")
        target = tip_dir / orig_name
        data = backup.read_bytes()
        if target.exists() and not os.access(target, os.W_OK):
            target.unlink()
        target.write_bytes(data)  # ---- 7
        return {"success": True, "restored": str(target)}

    def solve_tip(self, tip_num: int | str | None, keys: str | None = None) -> dict:
        """
        AI Solving Pipeline:
        1. Resets practice file to original
        2. Applies given keystrokes (or recommended keys if omitted)
        3. Grades result and returns structured evaluation report
        """
        t = self.get_tip_data(tip_num)
        if not t:
            return {"passed": False, "error": f"Tip {tip_num} not found"}

        tip_dir = self.get_tip_dir(t["tip_num"])
        if not tip_dir:
            return {"passed": False, "error": f"Directory for tip {tip_num} not found"}

        # 1. Reset first
        reset_res = self.reset_tip(t["tip_num"])  # ---- 8
        if not reset_res.get("success"):
            return {"passed": False, "error": reset_res.get("error", "Reset failed")}

        if keys is None:
            # Use recommended keys from dataset
            if isinstance(t["keys"], list):
                filtered = [k for k in t["keys"] if not re.search(r"[\uac00-\ud7a3]", k)]  # ---- 9
                keys = "".join(filtered)
            else:
                keys = str(t["keys"])
        elif not isinstance(keys, str):
            return {"passed": False, "error": "Invalid keystrokes: expected string"}

        p_file = tip_dir / t["practice_file"]

        # 2. Execute
        ok, res_text = self.execute_vim_keys(p_file, keys)
        if not ok:
            return {"passed": False, "error": res_text, "keys_used": keys}

        # 3. Grade
        grade = self.check_tip(t["tip_num"])
        grade["keys_used"] = keys
        return grade


# CLI Argument Parser
def main() -> None:  # ---- 10
    base_parser = argparse.ArgumentParser(add_help=False)
    base_parser.add_argument("--json", action="store_true", help="Output machine-readable JSON")

    parser = argparse.ArgumentParser(
        prog="omnivim",
        description="🥋 OmniVim AI Agent & Computer Use Interface",
        parents=[base_parser],
    )
    subparsers = parser.add_subparsers(dest="command")

    # tips
    p_tips = subparsers.add_parser("tips", parents=[base_parser], help="List all practice tips")
    p_tips.add_argument("--chapter", help="Filter by chapter")
    p_tips.add_argument("--keyword", help="Filter by keyword")

    # tip
    p_tip = subparsers.add_parser("tip", parents=[base_parser], help="Inspect a specific tip")
    p_tip.add_argument("id", type=int, help="Tip number (e.g. 1)")

    # exec
    p_exec = subparsers.add_parser("exec", parents=[base_parser], help="Execute Vim keystrokes headlessly on any file")
    p_exec.add_argument("--file", required=True, help="Target file path")
    p_exec.add_argument("--keys", required=True, help="Vim keystrokes (e.g. 'A;<Esc>j.j.')")

    # solve
    p_solve = subparsers.add_parser("solve", parents=[base_parser], help="Solve practice tip using Vim keystrokes")
    p_solve.add_argument("id", type=int, help="Tip number")
    p_solve.add_argument("--keys", help="Custom keystrokes (defaults to recommended solution)")

    # check
    p_check = subparsers.add_parser("check", parents=[base_parser], help="Grade a practice tip")
    p_check.add_argument("id", type=int, help="Tip number")

    # reset
    p_reset = subparsers.add_parser("reset", parents=[base_parser], help="Reset practice tip to original state")
    p_reset.add_argument("id", type=int, help="Tip number")

    # gui
    p_gui = subparsers.add_parser("gui", parents=[base_parser], help="Trigger OmniVim GUI action via macOS Computer Use bridge")
    p_gui.add_argument("action", help=f"Action name: {', '.join(sorted(ACTIONS.keys()))}")
    p_gui.add_argument("--app", help="Target application name (e.g. 'IntelliJ IDEA', 'CLion', 'Code')")

    # keymaps
    subparsers.add_parser("keymaps", parents=[base_parser], help="List unified cross-IDE keymap matrix")

    args = parser.parse_args()
    engine = OmniVimAI()

    if args.command == "tips":
        data = engine.list_tips(chapter=args.chapter, keyword=args.keyword)
        if args.json:
            print(json.dumps(data, ensure_ascii=False, indent=2))
        else:
            print(f"\n📋 OmniVim Tips ({len(data)} items):")
            for t in data:
                status = "✓ [DONE]" if t["completed"] else "○ [TODO]"
                print(f"  {status} Tip {t['tip_num']:02d}: {t['title']} ({t['chapter_title']})")

    elif args.command == "tip":
        data = engine.inspect_tip(args.id)
        if args.json:
            print(json.dumps(data, ensure_ascii=False, indent=2))
        else:
            if "error" in data:
                print(f"❌ {data['error']}", file=sys.stderr)
                sys.exit(1)
            print(f"\n🥋 Tip {data['tip_num']}: {data['title']} ({data['book_page']})")
            print(f"📖 Concept: {data['concept']}")
            print(f"🎯 Mission: {data['mission']}")
            print(f"⌨️  Keys   : {data['recommended_keys']}")
            print(f"📁 File   : {data['practice_path']}")
            print(f"Status    : {'Completed (PASS)' if data['completed'] else 'Pending'}")

    elif args.command == "exec":
        ok, res = engine.execute_vim_keys(args.file, args.keys)
        out = {
            "success": ok,
            "file": args.file,
            "keys": args.keys,
            "result": res if ok else None,
            "error": None if ok else res,
        }
        if args.json:
            print(json.dumps(out, ensure_ascii=False, indent=2))
        else:
            if ok:
                print(f"✓ Vim keys applied successfully to {args.file}")
            else:
                print(f"❌ Execution failed: {res}", file=sys.stderr)
                sys.exit(1)

    elif args.command == "solve":
        data = engine.solve_tip(args.id, keys=args.keys)
        if args.json:
            print(json.dumps(data, ensure_ascii=False, indent=2))
        else:
            if data.get("passed"):
                print(f"🎉 [PASS] Tip {args.id} solved successfully with keys: '{data.get('keys_used')}'")
            else:
                print(f"❌ [FAIL] Tip {args.id} failed:\n{data.get('diff', data.get('error'))}", file=sys.stderr)
                sys.exit(1)

    elif args.command == "check":
        data = engine.check_tip(args.id)
        if args.json:
            print(json.dumps(data, ensure_ascii=False, indent=2))
        else:
            if data.get("passed"):
                print(f"✓ [PASS] Tip {args.id} matches expected solution!")
            else:
                print(f"❌ [FAIL] Tip {args.id} differs:\n{data.get('diff')}", file=sys.stderr)
                sys.exit(1)

    elif args.command == "reset":
        data = engine.reset_tip(args.id)
        if args.json:
            print(json.dumps(data, ensure_ascii=False, indent=2))
        else:
            if data.get("success"):
                print(f"✓ Tip {args.id} restored to original state.")
            else:
                print(f"❌ Reset failed: {data.get('error')}", file=sys.stderr)
                sys.exit(1)

    elif args.command == "gui":
        ok, msg = send_gui_action(args.action, target_app=args.app)
        out = {"success": ok, "action": args.action, "app": args.app, "message": msg}
        if args.json:
            print(json.dumps(out, ensure_ascii=False, indent=2))
        else:
            if ok:
                print(f"✓ Computer Use: Injected '{args.action}' into {'active window' if not args.app else args.app}")
            else:
                print(f"❌ Computer Use error: {msg}", file=sys.stderr)
                sys.exit(1)

    elif args.command == "keymaps":
        km = {
            "leader": "<Space>",
            "actions": ACTIONS,
            "mnemonic_prefixes": {
                "<Space>e": "Explorer & Window Focus",
                "<Space>c": "Code Actions, Compile & Structure",
                "<Space>r": "Run & Test Execution",
                "<Space>t": "Terminal & Output Tool Windows",
                "<Space>f": "Find & Search",
                "<Space>b": "Buffer & Tab Management",
                "<Space>s": "Splits",
            },
        }
        if args.json:
            print(json.dumps(km, ensure_ascii=False, indent=2))
        else:
            print("Unified OmniVim Keymaps:")
            for k, v in km["mnemonic_prefixes"].items():
                print(f"  {k:<12} : {v}")

    else:
        parser.print_help()


if __name__ == "__main__":
    main()

# ======== 노트 ========
# 1 computer_use는 선택 의존
#   설명: macOS 전용 GUI 브리지라 import에 실패해도 엔진 전체는 돌아야 한다. 실패하면 ACTIONS를 비우고 send_gui_action을 항상 실패를 돌려주는 대역으로 바꾼다.
#   관련: scripts/computer_use.py
#   개념: 선택적 의존(graceful degradation)
# 2 Lua 문자열 이스케이프
#   설명: 키 입력과 shim 경로를 nvim -c 'lua ...' 안의 작은따옴표 Lua 리터럴로 넣으므로 역슬래시 · 따옴표 · 개행 · 캐리지리턴 · NUL 바이트를 모두 이스케이프한다.
#   개념: 이스케이프
# 3 nvim_feedkeys로 키 실행
#   설명: shim 로드, <Esc> 같은 표기를 termcode로 바꾸고, 'x' 모드로 끝까지 실행한 뒤 변경을 저장하고 종료한다. 사람이 에디터에서 치는 것과 같은 경로로 풀이를 검증한다.
#   관련: scripts/headless_plugin_shims.lua
#   개념: 헤드리스 실행
# 4 깨끗한 헤드리스 nvim과 python3 provider 가드
#   설명: --clean으로 사용자 설정을 배제하고 -n으로 스왑을 끄며, --cmd "let g:loaded_python3_provider = 0"으로 Neovim 0.12의 ftplugin/python.vim 오류를 막아 Python 4칸 들여쓰기 등 기본 ftplugin을 정상 로드한다.
#   개념: 재현성
# 5 10초 타임아웃과 임시 상태 디렉터리
#   설명: nvim이 멈춰도 채점기가 매달리지 않게 10초 타임아웃을 두고, XDG_STATE_HOME과 NVIM_LOG_FILE을 임시 디렉터리로 격리해 작업 폴더에 nvim.log가 남지 않게 한다.
# 6 채점은 바이트 단위 정확 일치
#   설명: read_bytes()로 바이트 동일 여부를 먼저 판정해 CRLF vs LF 차이도 놓치지 않고, 불일치 시에만 UTF-8 replace 디코딩으로 unified diff를 만든다.
#   관련: scripts/check.sh
#   개념: 바이트 정확 일치 채점
# 7 원본 백업에서 바이트 단위 복원
#   설명: 각 실습 폴더의 .original_* 파일이 편집 전 원본 상태의 단일 근거다. read_bytes()/write_bytes()로 개행 변환 없이 바이트 그대로 복원한다.
#   관련: scripts/generate_practice.py
# 8 풀이 전에 항상 reset
#   설명: solve를 몇 번 불러도 같은 결과가 나오도록(멱등) 먼저 원본으로 되돌린다. CI의 144팁 감사가 이 성질에 기대고 있다.
#   관련: .github/workflows/ci.yml
#   개념: 멱등
# 9 한글 키 항목 제외
#   설명: 데이터셋의 keys 목록에는 설명용 한글 문장이 섞여 있다. 한글이 든 항목은 실제 키 입력이 아니므로 거른다.
#   관련: scripts/data/all_tips.py (저장소에는 포함하지 않음)
# 10 CLI 진입점
#   설명: 서브커맨드 tips/tip/exec/solve/check/reset/gui/keymaps를 OmniVimAI 엔진에 연결한다. --json은 모든 서브커맨드가 공유해 에이전트가 기계 판독 출력을 얻는다. 실패하면 종료 코드 1이다.
#   관련: scripts/mcp_server.py
