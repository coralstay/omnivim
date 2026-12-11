# ---
# title: test_idempotency_and_properties
# description: omnivim 실행 프로그램의 멱등성·회귀·프로퍼티 불변식을 검증하는 이중 호환 테스트 스위트
# authors: [coralstay]
# license: AGPL-3.0-only
# status: draft
# created_date: '2026-12-11'
# updated_date: '2026-12-11'
# ---
# [왜] reset·check·install·generate_practice·audit_all·mcp_server·omnivim_ai의 멱등성 결함, 임시 파일 누수, 바이트 불일치 오판, JSON-RPC 크래시 재발을 자동으로 막기 위해 만든다.
# [동작] Hypothesis가 설치된 pytest 환경에서는 @given 프로퍼티 테스트를 실행하고, 순수 stdlib unittest 환경에서는 시드 고정 무작위 생성기(100회)로 동일 불변식을 격리된 임시 디렉터리·HOME에서 검증한다.
# [확인] python3 -m unittest 와 pytest(Hypothesis 활성) 양쪽 모두 통과하며, 실제 $HOME과 저장소 practice/를 변경하지 않음을 확인한다.
# [한계] macOS GUI 제어(computer_use.py)의 실제 osascript 주입과 fzf 대화형 TTY UI는 외부 화면·터미널 부작용을 막기 위해 모킹 및 비-TTY 경로로 검증한다.
"""
Regression and Property-Based Test Suite for OmniVim.
Dual-compatible: runs with Hypothesis under pytest and with a seeded stdlib
random generator (100+ iterations) under pure `python3 -m unittest`.
"""

from __future__ import annotations

import json
import os
import random
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import computer_use
import generate_practice
import interactive_menu
import mcp_server
from omnivim_ai import OmniVimAI, _lua_string, _parse_tip_num

try:
    from data.all_tips import TIPS
except ImportError:
    TIPS = []

try:
    from hypothesis import HealthCheck, given, settings
    from hypothesis import strategies as st

    HAS_HYPOTHESIS = True
except ImportError:  # pragma: no cover - stdlib fallback path
    HAS_HYPOTHESIS = False


def _rand_bytes(rng: random.Random, max_len: int = 80) -> bytes:
    """Deterministic generator producing text, CRLF, UTF-8, empty, and binary bytes."""
    mode = rng.randrange(5)
    if mode == 0:
        return b""
    if mode == 1:
        lines = [
            "".join(rng.choices("abcXYZ0123 \t가나다", k=rng.randint(0, 12)))
            for _ in range(rng.randint(1, 4))
        ]
        sep = rng.choice(["\n", "\r\n", "\r"])
        trailing = rng.choice(["", "\n", "\r\n"])
        return (sep.join(lines) + trailing).encode("utf-8")
    if mode == 2:
        return bytes(rng.getrandbits(8) for _ in range(rng.randint(1, max_len)))
    if mode == 3:
        return b"line1\x00line2\r\n" + bytes(rng.getrandbits(8) for _ in range(rng.randint(0, 16)))
    return rng.choice([b"a\n", b"a\r\n", b"a", b"\n", b"\r\n", b"\x00", b"\xff\xfe"])


def _rand_json_value(rng: random.Random, depth: int = 0) -> object:
    """Deterministic generator for arbitrary JSON values."""
    if depth >= 2:
        return rng.choice([None, True, False, 0, 1, -7, 3.14, "", "abc", "tip01"])
    kind = rng.randrange(7)
    if kind == 0:
        return None
    if kind == 1:
        return rng.choice([True, False])
    if kind == 2:
        return rng.randint(-50, 200)
    if kind == 3:
        return "".join(rng.choices("abc0123/_- \"'\\\n\t한글", k=rng.randint(0, 15)))
    if kind == 4:
        return [_rand_json_value(rng, depth + 1) for _ in range(rng.randint(0, 4))]
    if kind == 5:
        keys = ["jsonrpc", "id", "method", "params", "name", "arguments", "tip_id", "chapter", "keyword", "file_path", "keystrokes", "extra"]
        return {rng.choice(keys): _rand_json_value(rng, depth + 1) for _ in range(rng.randint(0, 5))}
    return {
        "jsonrpc": "2.0",
        "id": rng.choice([1, "req-1", None, True, []]),
        "method": rng.choice(["initialize", "ping", "tools/list", "tools/call", "notifications/initialized", "unknown/op", "", 123, None]),
        "params": _rand_json_value(rng, depth + 1),
    }


def _snapshot_tree(root: Path) -> dict[str, bytes | str]:
    """Captures relative paths and exact byte contents (or 'DIR') under root."""
    snap: dict[str, bytes | str] = {}
    for p in sorted(root.rglob("*")):
        rel = str(p.relative_to(root))
        if p.is_dir():
            snap[rel] = "DIR"
        elif p.is_file():
            snap[rel] = p.read_bytes()
    return snap


def _build_isolated_repo_copy(dst_root: Path, include_docs: bool = False) -> Path:
    """Copies OmniVim scripts, bin, configs into an isolated temporary repository."""
    shutil.copytree(REPO_ROOT / "configs", dst_root / "configs")
    shutil.copytree(REPO_ROOT / "bin", dst_root / "bin")
    shutil.copytree(REPO_ROOT / "scripts", dst_root / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy2(REPO_ROOT / "install.sh", dst_root / "install.sh")
    shutil.copy2(REPO_ROOT / "verify_all.sh", dst_root / "verify_all.sh")
    if include_docs:
        for doc in (
            "PROJECT_STRUCTURE.md",
            "README.md",
            "PRACTICE_GUIDE.md",
            "PRACTICAL_VIM_MAP.md",
            "JETBRAINS_VIM_KEYMAP_PRACTICE.md",
            "AGENTS.md",
            "GEMINI.md",
            "AI_AGENT_INTERFACE.md",
        ):
            src = REPO_ROOT / doc
            if src.is_file():
                shutil.copy2(src, dst_root / doc)
    return dst_root


def _make_stub_code_bin(stub_dir: Path) -> Path:
    """Creates a safe mock `code` CLI so tests never hit network or real VS Code."""
    stub_dir.mkdir(parents=True, exist_ok=True)
    code_stub = stub_dir / "code"
    code_stub.write_text(
        "#!/usr/bin/env bash\n"
        'if [ "${1:-}" = "--list-extensions" ]; then\n'
        "  echo 'vscodevim.vim'\n"
        "fi\n"
        "exit 0\n",
        encoding="utf-8",
    )
    code_stub.chmod(0o755)
    return stub_dir


if HAS_HYPOTHESIS:
    _JSON_SCALARS = st.one_of(
        st.none(),
        st.booleans(),
        st.integers(min_value=-1000, max_value=1000),
        st.floats(allow_nan=False, allow_infinity=False),
        st.text(max_size=24),
    )
    _JSON_VALUES = st.recursive(
        _JSON_SCALARS,
        lambda children: st.one_of(
            st.lists(children, max_size=4),
            st.dictionaries(st.text(max_size=12), children, max_size=5),
        ),
        max_leaves=12,
    )
    _SAFE_TOOLS = st.sampled_from(
        [
            "omnivim_list_tips",
            "omnivim_get_tip",
            "omnivim_get_unified_keymap",
            "omnivim_apply_vim_keys",
            "omnivim_trigger_gui_action",
            "unknown_tool",
        ]
    )
    _RPC_REQUEST_LINES = st.one_of(
        st.text(max_size=60),
        _JSON_VALUES.map(json.dumps),
        st.fixed_dictionaries(
            {
                "jsonrpc": st.sampled_from(["2.0", "1.0", None]),
                "id": st.one_of(st.none(), st.integers(-10, 100), st.text(max_size=8), st.booleans()),
                "method": st.one_of(
                    st.sampled_from(
                        [
                            "initialize",
                            "notifications/initialized",
                            "ping",
                            "tools/list",
                            "tools/call",
                            "unknown/method",
                        ]
                    ),
                    st.none(),
                    st.integers(),
                ),
                "params": st.one_of(
                    st.none(),
                    st.lists(st.integers(), max_size=2),
                    st.fixed_dictionaries(
                        {
                            "name": st.one_of(_SAFE_TOOLS, st.none(), st.integers()),
                            "arguments": st.one_of(
                                st.none(),
                                st.lists(st.text(max_size=5), max_size=2),
                                st.fixed_dictionaries(
                                    {},
                                    optional={
                                        "tip_id": st.one_of(st.none(), st.integers(-5, 200), st.text(max_size=8), st.booleans()),
                                        "chapter": st.one_of(st.none(), st.text(max_size=10), st.integers()),
                                        "keyword": st.one_of(st.none(), st.text(max_size=10), st.integers()),
                                        "file_path": st.one_of(st.none(), st.just("/nonexistent/omnivim_file"), st.integers()),
                                        "keystrokes": st.one_of(st.none(), st.text(max_size=10), st.integers()),
                                        "action": st.one_of(st.none(), st.text(max_size=15), st.integers()),
                                        "target_app": st.one_of(st.none(), st.text(max_size=15), st.integers()),
                                    },
                                ),
                            ),
                        }
                    ),
                ),
            }
        ).map(json.dumps),
    )


class TestResetAndCheckProperties(unittest.TestCase):
    """Property-based & regression tests for reset idempotency and check exactness."""

    def _assert_reset_python_invariant(self, original: bytes, mutated: bytes) -> None:
        with tempfile.TemporaryDirectory(prefix="omnivim_rst_py_") as td:
            root = Path(td)
            tip_dir = root / "practice" / "ch01_the_vim_way" / "tip01_meet_the_dot_command"
            tip_dir.mkdir(parents=True)
            orig_file = tip_dir / ".original_practice.js"
            prac_file = tip_dir / "practice.js"
            orig_file.write_bytes(original)
            prac_file.write_bytes(mutated)

            ai = OmniVimAI(root=root)
            r1 = ai.reset_tip(1)
            self.assertTrue(r1["success"])
            after1 = prac_file.read_bytes()
            self.assertEqual(after1, original)

            r2 = ai.reset_tip(1)
            self.assertTrue(r2["success"])
            after2 = prac_file.read_bytes()
            self.assertEqual(after2, original)
            self.assertEqual(after1, after2)
            self.assertEqual(orig_file.read_bytes(), original)

    def _assert_check_python_invariant(self, expected: bytes, actual: bytes) -> None:
        with tempfile.TemporaryDirectory(prefix="omnivim_chk_py_") as td:
            root = Path(td)
            tip_dir = root / "practice" / "ch01_the_vim_way" / "tip01_meet_the_dot_command"
            tip_dir.mkdir(parents=True)
            prac_file = tip_dir / "practice.js"
            exp_file = tip_dir / "expected_practice.js"
            prac_file.write_bytes(actual)
            exp_file.write_bytes(expected)

            ai = OmniVimAI(root=root)
            c1 = ai.check_tip(1)
            c2 = ai.check_tip(1)
            self.assertEqual(c1, c2)
            self.assertEqual(c1["passed"], actual == expected)
            if actual != expected:
                self.assertTrue(bool(c1["diff"]))
            else:
                self.assertEqual(c1["diff"], "")
            self.assertEqual(prac_file.read_bytes(), actual)
            self.assertEqual(exp_file.read_bytes(), expected)

    def _assert_reset_shell_invariant(self, original: bytes, mutated: bytes) -> None:
        with tempfile.TemporaryDirectory(prefix="omnivim rst 공백_") as td:
            tip_dir = Path(td) / "tip01_한글 dir"
            tip_dir.mkdir(parents=True)
            orig_file = tip_dir / ".original_practice.txt"
            prac_file = tip_dir / "practice.txt"
            orig_file.write_bytes(original)
            prac_file.write_bytes(mutated)

            r1 = subprocess.run(
                ["bash", str(SCRIPTS_DIR / "reset.sh"), str(tip_dir)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(r1.returncode, 0, r1.stderr)
            after1 = prac_file.read_bytes()
            self.assertEqual(after1, original)

            r2 = subprocess.run(
                ["bash", str(SCRIPTS_DIR / "reset.sh"), str(tip_dir)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(r2.returncode, 0, r2.stderr)
            after2 = prac_file.read_bytes()
            self.assertEqual(after2, original)
            self.assertEqual(after1, after2)

    def _assert_check_shell_invariant(self, expected: bytes, actual: bytes) -> None:
        with tempfile.TemporaryDirectory(prefix="omnivim chk 공백_") as td:
            base = Path(td)
            tip_dir = base / "tip01_검증 dir"
            iso_tmp = base / "iso_tmp"
            tip_dir.mkdir(parents=True)
            iso_tmp.mkdir()
            prac_file = tip_dir / "practice.txt"
            exp_file = tip_dir / "expected_practice.txt"
            prac_file.write_bytes(actual)
            exp_file.write_bytes(expected)

            env = os.environ.copy()
            env["TMPDIR"] = str(iso_tmp)

            c1 = subprocess.run(
                ["bash", str(SCRIPTS_DIR / "check.sh"), str(tip_dir)],
                capture_output=True,
                env=env,
                check=False,
            )
            c2 = subprocess.run(
                ["bash", str(SCRIPTS_DIR / "check.sh"), str(tip_dir)],
                capture_output=True,
                env=env,
                check=False,
            )
            expected_rc = 0 if actual == expected else 1
            self.assertEqual(c1.returncode, expected_rc)
            self.assertEqual(c2.returncode, expected_rc)
            # No leaked temporary diff files in TMPDIR
            self.assertEqual(list(iso_tmp.iterdir()), [])
            # Grading must not mutate files
            self.assertEqual(prac_file.read_bytes(), actual)
            self.assertEqual(exp_file.read_bytes(), expected)

    if HAS_HYPOTHESIS:

        @settings(max_examples=100, database=None, deadline=None, suppress_health_check=[HealthCheck.too_slow])
        @given(original=st.binary(max_size=128), mutated=st.binary(max_size=128))
        def test_property_reset_python_idempotent(self, original: bytes, mutated: bytes) -> None:
            self._assert_reset_python_invariant(original, mutated)

        @settings(max_examples=100, database=None, deadline=None, suppress_health_check=[HealthCheck.too_slow])
        @given(expected=st.binary(max_size=128), actual=st.binary(max_size=128))
        def test_property_check_python_byte_exact(self, expected: bytes, actual: bytes) -> None:
            self._assert_check_python_invariant(expected, actual)

        @settings(max_examples=40, database=None, deadline=None, suppress_health_check=[HealthCheck.too_slow])
        @given(original=st.binary(max_size=96), mutated=st.binary(max_size=96))
        def test_property_reset_shell_idempotent(self, original: bytes, mutated: bytes) -> None:
            self._assert_reset_shell_invariant(original, mutated)

        @settings(max_examples=40, database=None, deadline=None, suppress_health_check=[HealthCheck.too_slow])
        @given(expected=st.binary(max_size=96), actual=st.binary(max_size=96))
        def test_property_check_shell_byte_exact(self, expected: bytes, actual: bytes) -> None:
            self._assert_check_shell_invariant(expected, actual)

    else:  # pragma: no cover - stdlib fallback path

        def test_property_reset_python_idempotent(self) -> None:
            rng = random.Random(20261211)
            for _ in range(100):
                self._assert_reset_python_invariant(_rand_bytes(rng), _rand_bytes(rng))

        def test_property_check_python_byte_exact(self) -> None:
            rng = random.Random(20261212)
            for i in range(100):
                exp = _rand_bytes(rng)
                act = exp if i % 4 == 0 else _rand_bytes(rng)
                self._assert_check_python_invariant(exp, act)

        def test_property_reset_shell_idempotent(self) -> None:
            rng = random.Random(20261213)
            for _ in range(100):
                self._assert_reset_shell_invariant(_rand_bytes(rng), _rand_bytes(rng))

        def test_property_check_shell_byte_exact(self) -> None:
            rng = random.Random(20261214)
            for i in range(100):
                exp = _rand_bytes(rng)
                act = exp if i % 4 == 0 else _rand_bytes(rng)
                self._assert_check_shell_invariant(exp, act)

    def test_regression_crlf_vs_lf_and_single_byte_diff(self) -> None:
        """CRLF vs LF (1-byte difference) must FAIL in both check.sh and OmniVimAI.check_tip."""
        self._assert_check_python_invariant(b"hello\nworld\n", b"hello\r\nworld\n")
        self._assert_check_python_invariant(b"hello\n", b"hello")
        self._assert_check_python_invariant(b"hello\n", b"hello\n")
        self._assert_check_shell_invariant(b"hello\nworld\n", b"hello\r\nworld\n")
        self._assert_check_shell_invariant(b"hello\n", b"hello")
        self._assert_check_shell_invariant(b"hello\n", b"hello\n")

    def test_regression_reset_readonly_and_all_mode(self) -> None:
        """reset.sh and reset_tip must restore read-only files and --all must be idempotent."""
        with tempfile.TemporaryDirectory(prefix="omnivim_rst_all_") as td:
            tmp_repo = _build_isolated_repo_copy(Path(td) / "repo")
            for idx, sub in enumerate(["tip01_alpha", "tip02_공백 dir"], start=1):
                d = tmp_repo / "practice" / f"ch0{idx}_test" / sub
                d.mkdir(parents=True)
                orig = f"original {idx}\r\n".encode()
                (d / ".original_practice.txt").write_bytes(orig)
                pf = d / "practice.txt"
                pf.write_bytes(b"corrupted content\n")
                pf.chmod(stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)

            r1 = subprocess.run(
                ["bash", str(tmp_repo / "scripts" / "reset.sh"), "--all"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(r1.returncode, 0, r1.stderr)
            snap1 = _snapshot_tree(tmp_repo / "practice")

            r2 = subprocess.run(
                ["bash", str(tmp_repo / "scripts" / "reset.sh"), "--all"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(r2.returncode, 0, r2.stderr)
            snap2 = _snapshot_tree(tmp_repo / "practice")
            self.assertEqual(snap1, snap2)
            self.assertEqual(
                (tmp_repo / "practice" / "ch01_test" / "tip01_alpha" / "practice.txt").read_bytes(),
                b"original 1\r\n",
            )
            self.assertEqual(
                (tmp_repo / "practice" / "ch02_test" / "tip02_공백 dir" / "practice.txt").read_bytes(),
                b"original 2\r\n",
            )

    def test_regression_cli_edge_args_and_no_tmp_vim_diff_leak(self) -> None:
        """check/reset/practice handle invalid args, huge overflow ints, and never leak /tmp/vim_diff.txt."""
        sentinel = Path("/tmp/vim_diff.txt")
        existed_before = sentinel.exists()
        if not existed_before:
            # Ensure check.sh never creates /tmp/vim_diff.txt
            res = subprocess.run([str(REPO_ROOT / "bin" / "check"), "1"], capture_output=True, text=True, check=False)
            self.assertIn(res.returncode, (0, 1))
            self.assertFalse(sentinel.exists(), "/tmp/vim_diff.txt was leaked by bin/check")

        for tool in ("check", "reset"):
            bin_path = str(REPO_ROOT / "bin" / tool)
            self.assertEqual(subprocess.run([bin_path, "--help"], capture_output=True, check=False).returncode, 0)
            self.assertEqual(subprocess.run([bin_path], capture_output=True, check=False).returncode, 1)
            self.assertEqual(subprocess.run([bin_path, "nonexistent_tip_xyz"], capture_output=True, check=False).returncode, 1)
            # Huge integer must not overflow bash 64-bit arithmetic and alias to a real tip
            self.assertEqual(subprocess.run([bin_path, "99999999999999999999"], capture_output=True, check=False).returncode, 1)

        # practice.sh invalid option must exit 1 (regression: previously exited 0)
        p_bin = str(REPO_ROOT / "bin" / "practice")
        self.assertEqual(subprocess.run([p_bin, "--help"], capture_output=True, check=False).returncode, 0)
        self.assertEqual(subprocess.run([p_bin, "--list"], capture_output=True, check=False).returncode, 0)
        self.assertEqual(subprocess.run([p_bin, "1", "--unknown-flag"], capture_output=True, check=False).returncode, 1)
        self.assertEqual(subprocess.run([p_bin, "nonexistent_tip_xyz"], capture_output=True, check=False).returncode, 1)

        # practice.sh launches editor cleanly even when path contains spaces, unicode, and single quote
        with tempfile.TemporaryDirectory(prefix="omnivim_prac_") as td:
            base = Path(td)
            weird_dir = base / "tip01_연습 'dir'"
            weird_dir.mkdir()
            (weird_dir / "README.md").write_text("# Tip 1: Weird Path\nMission line\n", encoding="utf-8")
            pfile = weird_dir / "practice.txt"
            pfile.write_text("hello\n", encoding="utf-8")
            stub_bin = base / "stub_bin"
            stub_bin.mkdir()
            recorded = base / "recorded_arg.txt"
            vim_stub = stub_bin / "vim"
            vim_stub.write_text(f'#!/usr/bin/env bash\nprintf "%s" "$1" > "{recorded}"\n', encoding="utf-8")
            vim_stub.chmod(0o755)
            env = os.environ.copy()
            env["PATH"] = f"{stub_bin}:{env['PATH']}"
            rp = subprocess.run(
                ["bash", str(SCRIPTS_DIR / "practice.sh"), str(weird_dir), "--vim"],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(rp.returncode, 0, rp.stderr)
            self.assertEqual(Path(recorded.read_text(encoding="utf-8")).resolve(), pfile.resolve())


class TestDataAndScaffolderIntegrity(unittest.TestCase):
    """Dataset integrity for all_tips.py and idempotency for generate_practice.py."""

    @unittest.skipUnless(bool(TIPS), "scripts/data/all_tips.py not present in public checkout")
    def test_all_tips_dataset_invariants(self) -> None:
        self.assertEqual(len(TIPS), 144)
        self.assertEqual([t["tip_num"] for t in TIPS], list(range(1, 145)))

        seen_paths = set()
        seen_tip_ids = set()
        required_keys = {
            "tip_num",
            "chapter_id",
            "chapter_title",
            "tip_id",
            "title",
            "book_page",
            "concept",
            "mission",
            "keys",
            "practice_file",
            "practice_content",
            "expected_content",
        }
        for t in TIPS:
            self.assertTrue(required_keys.issubset(t.keys()), f"Missing keys in tip {t.get('tip_num')}")
            self.assertTrue(t["practice_file"].startswith("practice."))
            self.assertNotEqual(
                t["practice_content"],
                t["expected_content"],
                f"Tip {t['tip_num']} has identical practice and expected content",
            )
            self.assertTrue(t["tip_id"].startswith(f"tip{t['tip_num']:02d}_"))
            self.assertTrue(bool(t["keys"]))
            path_key = (t["chapter_id"], t["tip_id"])
            self.assertNotIn(path_key, seen_paths)
            self.assertNotIn(t["tip_id"], seen_tip_ids)
            seen_paths.add(path_key)
            seen_tip_ids.add(t["tip_id"])
            # README generation is deterministic
            self.assertEqual(generate_practice.generate_readme(t), generate_practice.generate_readme(t))

    @unittest.skipUnless(bool(TIPS), "scripts/data/all_tips.py not present in public checkout")
    def test_generate_practice_idempotency_and_verify_mode(self) -> None:
        with tempfile.TemporaryDirectory(prefix="omnivim_gen_") as td:
            out_dir = Path(td) / "practice_out"

            # --verify on non-existent directory must fail (exit 1) and NOT create directory
            rc_missing = generate_practice.scaffold(verify_only=True, practice_dir=out_dir)
            self.assertEqual(rc_missing, 1)
            self.assertFalse(out_dir.exists())

            # Run 1: scaffold all 144 tips
            self.assertEqual(generate_practice.scaffold(force=False, verify_only=False, practice_dir=out_dir), 0)
            snap1 = _snapshot_tree(out_dir)
            self.assertEqual(len(list(out_dir.glob("*/tip*"))), 144)

            # --verify succeeds after scaffolding
            self.assertEqual(generate_practice.scaffold(verify_only=True, practice_dir=out_dir), 0)

            # Run 2: strictly idempotent
            self.assertEqual(generate_practice.scaffold(force=False, verify_only=False, practice_dir=out_dir), 0)
            snap2 = _snapshot_tree(out_dir)
            self.assertEqual(snap1, snap2)

            # User edit in practice.* must be preserved when force=False, while missing .original_* is healed
            tip1_dir = out_dir / "ch01_the_vim_way" / "tip01_meet_the_dot_command"
            (tip1_dir / "practice.js").write_text("// learner edit\n", encoding="utf-8")
            (tip1_dir / ".original_practice.js").unlink()
            self.assertEqual(generate_practice.scaffold(verify_only=True, practice_dir=out_dir), 1)

            self.assertEqual(generate_practice.scaffold(force=False, verify_only=False, practice_dir=out_dir), 0)
            self.assertEqual((tip1_dir / "practice.js").read_text(encoding="utf-8"), "// learner edit\n")
            self.assertTrue((tip1_dir / ".original_practice.js").is_file())
            self.assertEqual(generate_practice.scaffold(verify_only=True, practice_dir=out_dir), 0)

            # force=True resets practice.* back to original
            self.assertEqual(generate_practice.scaffold(force=True, verify_only=False, practice_dir=out_dir), 0)
            self.assertEqual(_snapshot_tree(out_dir), snap1)


class TestMCPServerProperties(unittest.TestCase):
    """Crash-resistance and determinism tests for scripts/mcp_server.py."""

    def _assert_mcp_line_no_crash(self, raw_line: str) -> None:
        with mock.patch.object(mcp_server, "send_gui_action", return_value=(False, "mocked-gui")):
            res = mcp_server.process_request_line(raw_line)
        if res is not None:
            self.assertIsInstance(res, dict)
            self.assertEqual(res.get("jsonrpc"), "2.0")
            self.assertTrue(("result" in res) ^ ("error" in res))
            if "error" in res:
                self.assertIsInstance(res["error"].get("code"), int)
                self.assertIsInstance(res["error"].get("message"), str)
            # Response must be JSON-serializable cleanly
            encoded = json.dumps(res)
            self.assertIsInstance(json.loads(encoded), dict)

    if HAS_HYPOTHESIS:

        @settings(max_examples=150, database=None, deadline=None, suppress_health_check=[HealthCheck.too_slow])
        @given(line=_RPC_REQUEST_LINES)
        def test_property_mcp_arbitrary_jsonrpc_never_crashes(self, line: str) -> None:
            self._assert_mcp_line_no_crash(line)

    else:  # pragma: no cover - stdlib fallback path

        def test_property_mcp_arbitrary_jsonrpc_never_crashes(self) -> None:
            rng = random.Random(20261215)
            bad_samples = ["", "   ", "{bad json", "null", "[]", "123", '"str"', "true", "{}"]
            for s in bad_samples:
                self._assert_mcp_line_no_crash(s)
            for _ in range(150):
                val = _rand_json_value(rng)
                self._assert_mcp_line_no_crash(json.dumps(val))

    def test_mcp_stdio_determinism_and_malformed_stream(self) -> None:
        """Running mcp_server.py over stdio handles malformed lines + returns deterministic JSON-RPC responses."""
        requests = [
            "{broken json",
            "null",
            "[1, 2, 3]",
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "ping"}),
            json.dumps({"jsonrpc": "2.0", "id": 3, "method": "tools/list"}),
            json.dumps({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": None}),
            json.dumps({"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "omnivim_get_unified_keymap", "arguments": {}}}),
            json.dumps({"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "omnivim_get_tip", "arguments": {"tip_id": None}}}),
            json.dumps({"jsonrpc": "2.0", "id": 7, "method": "unknown/method"}),
        ]
        payload = "\n".join(requests) + "\n"

        r1 = subprocess.run([sys.executable, str(SCRIPTS_DIR / "mcp_server.py")], input=payload, capture_output=True, text=True, check=False)
        r2 = subprocess.run([sys.executable, str(SCRIPTS_DIR / "mcp_server.py")], input=payload, capture_output=True, text=True, check=False)
        self.assertEqual(r1.returncode, 0, r1.stderr)
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertEqual(r1.stdout, r2.stdout)

        parsed = [json.loads(line) for line in r1.stdout.splitlines() if line.strip()]
        # notifications/initialized produces no response -> 10 responses for 11 lines
        self.assertEqual(len(parsed), 10)
        self.assertEqual(parsed[0]["error"]["code"], -32700)
        self.assertEqual(parsed[1]["error"]["code"], -32600)
        self.assertEqual(parsed[2]["error"]["code"], -32600)
        self.assertEqual(parsed[3]["result"]["serverInfo"]["name"], "omnivim-mcp-server")
        self.assertEqual(parsed[4]["result"], {})
        self.assertEqual(len(parsed[5]["result"]["tools"]), 6)
        self.assertEqual(parsed[6]["error"]["code"], -32602)
        self.assertEqual(parsed[9]["error"]["code"], -32601)


class TestInstallVerifyAuditAndAIIsolated(unittest.TestCase):
    """End-to-end idempotency & regression tests in strictly isolated HOME/TMPDIR."""

    def test_install_sh_idempotent_fresh_and_existing_home(self) -> None:
        """install.sh run twice in isolated HOME (with spaces, unicode, quote) satisfies f(f(x)) == f(x)."""
        with tempfile.TemporaryDirectory(prefix="omnivim_inst_") as td:
            base = Path(td)
            fake_home = base / "홈 dir 'iso'"
            fake_home.mkdir()
            # Pre-create a JetBrains IDE profile directory
            jb_base = (
                fake_home / "Library" / "Application Support" / "JetBrains"
                if sys.platform == "darwin"
                else fake_home / ".config" / "JetBrains"
            )
            (jb_base / "PyCharm2025.1").mkdir(parents=True)

            # Also pre-populate a custom user ~/.vimrc to verify lazy backup on Run 1 and no duplicate on Run 2
            custom_vimrc = b'" my custom vimrc\n'
            (fake_home / ".vimrc").write_bytes(custom_vimrc)

            tmp_repo = _build_isolated_repo_copy(base / "repo", include_docs=True)
            stub_bin = _make_stub_code_bin(base / "stub_bin")

            env = os.environ.copy()
            env["HOME"] = str(fake_home)
            env["PATH"] = f"{stub_bin}:{env['PATH']}"

            # Before install: verify_all.sh MUST exit 1 (regression)
            pre_verify = subprocess.run(["bash", str(tmp_repo / "verify_all.sh")], env=env, capture_output=True, text=True, check=False)
            self.assertEqual(pre_verify.returncode, 1)

            # Run 1 of install.sh
            r1 = subprocess.run(["bash", str(tmp_repo / "install.sh")], env=env, capture_output=True, text=True, check=False)
            self.assertEqual(r1.returncode, 0, f"stdout:\n{r1.stdout}\nstderr:\n{r1.stderr}")
            snap1 = _snapshot_tree(fake_home)
            # Backup was created for differing ~/.vimrc, and no ~/.viminfo leaked
            backup_dirs = list((fake_home / ".vim_ide_backups").glob("*"))
            self.assertEqual(len(backup_dirs), 1)
            self.assertEqual((backup_dirs[0] / ".vimrc").read_bytes(), custom_vimrc)
            self.assertFalse((fake_home / ".viminfo").exists())

            # Run 2 of install.sh: strictly idempotent (zero new backup dirs, zero file diffs)
            r2 = subprocess.run(["bash", str(tmp_repo / "install.sh")], env=env, capture_output=True, text=True, check=False)
            self.assertEqual(r2.returncode, 0, f"stdout:\n{r2.stdout}\nstderr:\n{r2.stderr}")
            snap2 = _snapshot_tree(fake_home)
            self.assertEqual(snap1, snap2)

            # verify_all.sh run 2x consecutively exits 0 and leaks no .viminfo
            v1 = subprocess.run(["bash", str(tmp_repo / "verify_all.sh")], env=env, capture_output=True, text=True, check=False)
            v2 = subprocess.run(["bash", str(tmp_repo / "verify_all.sh")], env=env, capture_output=True, text=True, check=False)
            self.assertEqual(v1.returncode, 0, v1.stdout)
            self.assertEqual(v2.returncode, 0, v2.stdout)
            self.assertEqual(_snapshot_tree(fake_home), snap2)

            # audit_all.py run 2x consecutively in isolated repo + isolated HOME exits 0 & leaks no nvim.log
            a1 = subprocess.run(
                [sys.executable, str(tmp_repo / "scripts" / "audit_all.py")],
                cwd=str(tmp_repo),
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            a2 = subprocess.run(
                [sys.executable, str(tmp_repo / "scripts" / "audit_all.py")],
                cwd=str(tmp_repo),
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(a1.returncode, 0, f"audit1 failed:\n{a1.stdout}\n{a1.stderr}")
            self.assertEqual(a2.returncode, 0, f"audit2 failed:\n{a2.stdout}\n{a2.stderr}")
            self.assertFalse((tmp_repo / "nvim.log").exists())
            self.assertEqual(_snapshot_tree(fake_home), snap2)

            # Regression: broken keymaps.lua must cause audit_all.py to FAIL (exit 1)
            (fake_home / ".config" / "nvim" / "lua" / "config" / "keymaps.lua").write_text(
                "this is invalid lua syntax !!!\n", encoding="utf-8"
            )
            a_bad = subprocess.run(
                [sys.executable, str(tmp_repo / "scripts" / "audit_all.py")],
                cwd=str(tmp_repo),
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(a_bad.returncode, 1)
            self.assertIn("Neovim keymaps.lua 실행 에러", a_bad.stdout)

    def test_omnivim_ai_solve_idempotency_and_edge_inputs(self) -> None:
        """solve_tip (including Tip 22 Python indent regression & Tip 144) is idempotent and edge-safe."""
        with tempfile.TemporaryDirectory(prefix="omnivim_ai_iso_") as td:
            base = Path(td)
            tmp_root = base / "repo 'with space'"
            shutil.copytree(REPO_ROOT / "practice", tmp_root / "practice")
            (tmp_root / "scripts").mkdir()
            shutil.copy2(SCRIPTS_DIR / "headless_plugin_shims.lua", tmp_root / "scripts" / "headless_plugin_shims.lua")

            ai = OmniVimAI(root=tmp_root)

            # Tip 1, Tip 22 (Python ftplugin regression), Tip 144 (vim-exchange shim)
            for tip_num in (1, 22, 144):
                s1 = ai.solve_tip(tip_num)
                s2 = ai.solve_tip(tip_num)
                self.assertTrue(s1.get("passed"), f"Tip {tip_num} run 1 failed: {s1}")
                self.assertTrue(s2.get("passed"), f"Tip {tip_num} run 2 failed: {s2}")
                self.assertEqual(s1, s2)
            self.assertFalse((tmp_root / "nvim.log").exists())

            # execute_vim_keys with quotes/newlines in keys and space+quote in file path
            sample = tmp_root / "sample file '1'.txt"
            sample.write_text("hello\n", encoding="utf-8")
            ok, out = ai.execute_vim_keys(sample, 'A "world"<Esc>')
            self.assertTrue(ok, out)
            self.assertEqual(out, 'hello "world"\n')

            # Invalid inputs must return structured error dicts, never crash
            for bad_id in (None, "abc", True, False, -1, 0, 999999):
                self.assertIsNone(ai.get_tip_data(bad_id))
                self.assertIsNone(ai.get_tip_dir(bad_id))
                self.assertIn("error", ai.inspect_tip(bad_id))
                self.assertFalse(ai.check_tip(bad_id)["passed"])
                self.assertFalse(ai.reset_tip(bad_id)["success"])
                self.assertFalse(ai.solve_tip(bad_id)["passed"])

            self.assertEqual(_parse_tip_num("Tip08"), 8)
            self.assertIn("\\n", _lua_string("a\nb'c"))

    def test_computer_use_and_interactive_menu_safe_behaviors(self) -> None:
        """computer_use escapes target_app & rejects bad inputs; interactive_menu fails cleanly on non-TTY."""
        # computer_use CLI --list and missing args
        r_list = subprocess.run([sys.executable, str(SCRIPTS_DIR / "computer_use.py"), "--list"], capture_output=True, text=True, check=False)
        self.assertEqual(r_list.returncode, 0)
        self.assertIn("compile", r_list.stdout)

        r_empty = subprocess.run([sys.executable, str(SCRIPTS_DIR / "computer_use.py")], capture_output=True, text=True, check=False)
        self.assertEqual(r_empty.returncode, 1)

        # Invalid action / non-string inputs
        ok, _ = computer_use.send_gui_action("not-a-real-action")
        self.assertFalse(ok)
        ok_none, _ = computer_use.send_gui_action(None)  # type: ignore[arg-type]
        self.assertFalse(ok_none)

        # Target app quotes are escaped before osascript invocation (mocked)
        captured: list[str] = []

        def fake_run(script: str) -> tuple[bool, str]:
            captured.append(script)
            return True, "ok"

        with mock.patch.object(computer_use, "run_applescript", side_effect=fake_run):
            ok_esc, _ = computer_use.send_gui_action("compile", target_app='IntelliJ "IDEA"\\Test')
            self.assertTrue(ok_esc)
            self.assertIn('tell application "IntelliJ \\"IDEA\\"\\\\Test" to activate', captured[0])

        # interactive_menu non-TTY exits 1
        r_menu = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "interactive_menu.py")],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(r_menu.returncode, 1)

        # filter_tips deterministic search
        if TIPS:
            self.assertEqual(len(interactive_menu.filter_tips("")), 144)
            self.assertEqual([t["tip_num"] for t in interactive_menu.filter_tips("1")], [1])
            self.assertEqual(interactive_menu.filter_tips("zzz_nonexistent_query_xyz"), [])


if __name__ == "__main__":
    unittest.main()
