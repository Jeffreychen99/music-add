"""Interactive terminal menus and prompts."""

import os
import re
import shutil
import sys
import unicodedata


def terminal_selection(items, render, label):
    """Unbuffered terminal menu with the first row highlighted."""
    import select
    import termios
    import tty

    fd = sys.stdin.fileno()
    original = termios.tcgetattr(fd)
    selected = 0
    digits = ""
    drawn_lines = 0
    offset = 0

    def fit(text, width):
        text = re.sub(r"[\x00-\x1f\x7f-\x9f]", " ", text)
        result, used = "", 0
        for char in text:
            size = (
                0
                if unicodedata.combining(char)
                else (2 if unicodedata.east_asian_width(char) in ("W", "F") else 1)
            )
            if used + size > width - 1:
                return result + "…"
            result += char
            used += size
        return result

    def draw():
        nonlocal drawn_lines, offset
        columns, rows = shutil.get_terminal_size((80, 24))
        capacity = max(1, min(rows - 6, len(items)))
        if selected is not None:
            offset = min(offset, selected)
            offset = max(offset, selected - capacity + 1)
        offset = min(offset, max(0, len(items) - capacity))
        lines = [
            fit(label, max(8, columns - 1)),
            fit(
                "↑/↓ move · Enter to select · number jumps · q cancels",
                max(8, columns - 1),
            ),
        ]
        for index in range(offset, min(offset + capacity, len(items))):
            active = index == selected
            text = fit(
                ("❯ " if active else "  ")
                + str(index + 1)
                + ". "
                + render(items[index]),
                max(8, columns - 1),
            )
            lines.append("\033[7m" + text + "\033[0m" if active else text)
        if len(items) > capacity:
            lines.append(
                f"Showing {offset + 1}–{min(offset + capacity, len(items))} of {len(items)}"
            )
        if drawn_lines:
            print(f"\033[{drawn_lines}A", end="")
        for line in lines:
            print("\r\033[2K" + line)
        for _ in range(max(0, drawn_lines - len(lines))):
            print("\r\033[2K")
        drawn_lines = max(drawn_lines, len(lines))
        sys.stdout.flush()

    try:
        # Discard pasted newlines/typeahead left over from earlier prompts.
        termios.tcflush(fd, termios.TCIFLUSH)
        tty.setcbreak(fd)
        print("\033[?25l", end="", flush=True)
        while True:
            draw()
            char = os.read(fd, 1).decode("utf-8", errors="ignore")
            if char in ("q", "Q", "\x03"):
                raise KeyboardInterrupt
            if char == "\x04":
                raise EOFError("Input closed; nothing selected.")
            if char == "\x1b":
                sequence = b""
                while select.select([fd], [], [], 0.05)[0]:
                    sequence += os.read(fd, 1)
                    if sequence.endswith((b"A", b"B")):
                        break
                if sequence in (b"[A", b"[B"):
                    delta = -1 if sequence == b"[A" else 1
                    selected = (
                        ((selected + delta) % len(items))
                        if selected is not None
                        else (len(items) - 1 if delta < 0 else 0)
                    )
                    digits = ""
            elif char.isdigit():
                digits += char
                number = int(digits)
                selected = number - 1 if 1 <= number <= len(items) else None
            elif char in ("\x7f", "\b"):
                digits = digits[:-1]
                selected = (
                    int(digits) - 1
                    if digits and 1 <= int(digits) <= len(items)
                    else None
                )
            elif char in ("\n", "\r") and selected is not None:
                return items[selected]
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, original)
        print("\033[0m\033[?25h", end="", flush=True)


def choose(items, render, label="Select"):
    if not items:
        raise ValueError("No choices available.")
    print()
    if sys.stdin.isatty() and os.name == "posix":
        result = terminal_selection(items, render, label)
    else:
        print(label)
        for i, item in enumerate(items, 1):
            print(f"  {i}. {render(item)}")
        while True:
            answer = input(f"Type a number (1–{len(items)}), or q to cancel: ").strip()
            if answer.lower() == "q":
                raise KeyboardInterrupt
            if answer.isdigit() and 1 <= int(answer) <= len(items):
                result = items[int(answer) - 1]
                break
            print("Please choose an option explicitly; blank input selects nothing.")
    print("Selected: " + render(result))
    return result


def ask(label, default=""):
    value = input("{}{}: ".format(label, f" [{default}]" if default else "")).strip()
    return value or default


def confirm(message):
    return input(message + " [y/N]: ").strip().lower() in ("y", "yes")
