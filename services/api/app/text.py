"""Shared text field types for request bodies."""

from typing import Annotated

from pydantic import StringConstraints

# Leading/trailing spaces are dropped before length checks, so "   " fails a min_length=1 name.
Text = Annotated[str, StringConstraints(strip_whitespace=True)]
