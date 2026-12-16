"""Interactive audio-boundary review."""

from .audio import (
    parse_timestamp,
    preview_boundaries,
    scan_boundaries,
    timestamp,
    trim_audio,
    validate_fades,
)
from .menu import ask, choose


def review_options(scan, start, end, fade_in, fade_out):
    """Put the evidence-based suggestion or user's pending edits first."""
    duration = scan["duration"]
    has_edits = start > 0 or end < duration or fade_in or fade_out
    options = {}
    if has_edits:
        unchanged_suggestion = (
            start == scan["start"] and end == scan["end"] and not (fade_in or fade_out)
        )
        if unchanged_suggestion:
            options["apply"] = (
                f"Suggested: trim edge silence ({start:.2f}s start / {duration - end:.2f}s end)"
            )
        else:
            options["apply"] = (
                f"Apply my edits: {timestamp(start)}–{timestamp(end)} · fades {fade_in:.2f}s / {fade_out:.2f}s"
            )
        options["keep"] = "Keep full audio instead"
    else:
        options["keep"] = "Suggested: keep full audio (no edge silence detected)"
    options.update(
        {
            "preview": "Preview around start/end boundaries",
            "manual": "Set start/end times myself",
            "fades": "Set fade-in / fade-out",
            "cancel": "Cancel import",
        }
    )
    return options


def review_audio(src, work, expected=None):
    print("Scanning beginning and end of audio…")
    scan = scan_boundaries(src)
    duration = scan["duration"]
    start, end = scan["start"], scan["end"]
    has_cut = start > 0 or end < duration
    fade_in = fade_out = 0.0
    if has_cut:
        print(
            f"Possible removable silence: start {start:.2f}s; end {duration - end:.2f}s."
        )
    else:
        print(
            "No leading/trailing silence detected. Speech/effects may still be present."
        )
    for left, right in scan["edge_gaps"]:
        print(
            f"Pause near an edge: {timestamp(left)}–{timestamp(right)}. Preview to judge whether surrounding audio belongs."
        )
    if expected and abs(duration - expected) > 5:
        print(
            f"Source is {duration - expected:+.1f}s vs selected recording; this does not identify where extra audio is."
        )
    while True:
        options = review_options(scan, start, end, fade_in, fade_out)
        action = choose(
            list(options), options.__getitem__, "Review audio before normalization"
        )
        if action == "cancel":
            raise KeyboardInterrupt
        if action == "preview":
            preview_boundaries(src, work, start, end, duration, fade_in, fade_out)
            continue
        if action == "fades":
            print(
                "Fades soften boundary noise; they do not separate it from music. Use 0 to disable."
            )
            try:
                new_in = parse_timestamp(
                    ask("Fade-in duration (seconds)", str(fade_in))
                )
                new_out = parse_timestamp(
                    ask("Fade-out duration (seconds)", str(fade_out))
                )
                validate_fades(new_in, new_out, end - start)
                fade_in, fade_out = new_in, new_out
            except ValueError as e:
                print("Invalid fades: " + str(e))
            continue
        if action == "manual":
            try:
                new_start = parse_timestamp(
                    ask("Keep audio from (seconds or M:SS)", timestamp(start))
                )
                new_end = parse_timestamp(
                    ask("Keep audio until (seconds or M:SS)", timestamp(end))
                )
                if duration < new_end <= duration + 0.001:
                    new_end = duration
                if not (0 <= new_start < new_end <= duration):
                    raise ValueError("Require 0 ≤ start < end ≤ original duration.")
                validate_fades(fade_in, fade_out, new_end - new_start)
                start, end = new_start, new_end
            except ValueError as e:
                print("Invalid trim: " + str(e))
            continue
        if action == "keep":
            start, end = 0, duration
            fade_in = fade_out = 0.0
        report = dict(
            scan,
            kept_start=start,
            kept_end=end,
            trimmed=start > 0 or end < duration,
            fade_in_seconds=fade_in,
            fade_out_seconds=fade_out,
        )
        if report["trimmed"] or fade_in or fade_out:
            dest = work / "trimmed.wav"
            trim_audio(src, dest, start, end, fade_in, fade_out)
            return dest, report
        return src, report
