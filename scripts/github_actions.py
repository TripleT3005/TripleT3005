#!/usr/bin/env python3
import os
import uuid


# Outputs
def output_lines(values):
    lines = []
    for key, value in values.items():
        text = str(value)
        if "\n" in text or "\r" in text:
            # GitHub reads a value spanning several lines up to a delimiter line that must not occur in the value.
            delimiter = f"ghadelimiter_{uuid.uuid4()}"
            lines.append(f"{key}<<{delimiter}\n{text}\n{delimiter}\n")
        else:
            lines.append(f"{key}={text}\n")
    return "".join(lines)


def write_outputs(values):
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(output_lines(values))
