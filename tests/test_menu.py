import unittest
from unittest.mock import patch

from music_add import menu
from tests.support import TerminalMenu


class MenuTests(unittest.TestCase):
    def test_text_input_requires_an_explicit_number(self):
        with patch.object(menu.sys.stdin, "isatty", return_value=False), patch(
            "builtins.input", side_effect=["", "", "2"]
        ):
            self.assertEqual(menu.choose(["first", "manual"], str), "manual")

    def test_arrows_move_the_initial_highlight(self):
        with TerminalMenu(["first", "manual"]) as terminal:
            terminal.wait_for(b"1. first\x1b[0m")
            terminal.send(b"\x1b[B\r")
            terminal.wait_for(b"RESULT=manual")
            self.assertEqual(terminal.process.wait(timeout=5), 0)
            self.assertIn(b"\x1b[?25h", terminal.output)

    def test_long_list_scrolls_in_a_short_terminal(self):
        with TerminalMenu([f"option-{i}" for i in range(1, 13)], rows=12) as terminal:
            terminal.wait_for(b"Showing 1")
            terminal.send(b"12")
            terminal.wait_for(b"12. option-12\x1b[0m")
            terminal.send(b"\r")
            terminal.wait_for(b"RESULT=option-12")

    def test_nine_options_fit_and_enter_confirms_first(self):
        with TerminalMenu([str(i) for i in range(1, 10)]) as terminal:
            terminal.wait_for(b"9. 9")
            self.assertIn(b"1. 1\x1b[0m", terminal.output)
            self.assertNotIn(b"Showing", terminal.output)
            terminal.send(b"\r")
            terminal.wait_for(b"RESULT=1")

    def test_cancellation_restores_terminal_cursor(self):
        with TerminalMenu(["first", "second"]) as terminal:
            terminal.wait_for(b"1. first\x1b[0m")
            terminal.send(b"q")
            terminal.wait_for(b"\x1b[?25h")
            self.assertNotIn(b"RESULT=", terminal.output)
