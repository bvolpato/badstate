"""Parse the values that TLC prints: numbers, strings, sets, sequences, records, and functions."""

import re
from typing import Any

TOKEN = re.compile(
    r'\s*(?:(?P<num>-?\d+)|(?P<str>"(?:[^"\\]|\\.)*")|(?P<op><<|>>|\|->|:>|@@|\.\.|[{}\[\](),])'
    r"|(?P<name>[A-Za-z_][A-Za-z0-9_!]*))"
)


def tokenize(text: str) -> list[tuple[str, str]]:
    tokens, position = [], 0
    text = text.strip()
    while position < len(text):
        match = TOKEN.match(text, position)
        if not match:
            raise ValueError(f"not a TLA+ value at {text[position : position + 30]!r}")
        tokens.append((match.lastgroup, match.group(match.lastgroup)))
        position = match.end()
        while position < len(text) and text[position].isspace():
            position += 1
    return tokens


class Parser:
    def __init__(self, text: str):
        self.tokens, self.position = tokenize(text), 0

    def peek(self) -> str | None:
        return self.tokens[self.position][1] if self.position < len(self.tokens) else None

    def take(self, expected: str | None = None) -> tuple[str, str]:
        token = self.tokens[self.position]
        if expected is not None and token[1] != expected:
            raise ValueError(f"expected {expected!r}, found {token[1]!r}")
        self.position += 1
        return token

    def sequence(self, close: str) -> list[Any]:
        items = []
        while self.peek() != close:
            items.append(self.value())
            if self.peek() == ",":
                self.take()
        self.take(close)
        return items

    def value(self) -> Any:
        kind, text = self.take()
        if kind == "num":
            if self.peek() == "..":
                self.take()
                return list(range(int(text), int(self.take()[1]) + 1))
            return int(text)
        if kind == "str":
            return text[1:-1].replace('\\"', '"').replace("\\\\", "\\")
        if kind == "name":
            return {"TRUE": True, "FALSE": False}.get(text, text)
        if text == "<<":
            return self.sequence(">>")
        if text == "{":
            return self.sequence("}")
        if text == "[":
            record = {}
            while self.peek() != "]":
                key = self.take()[1]
                self.take("|->")
                record[key] = self.value()
                if self.peek() == ",":
                    self.take()
            self.take("]")
            return record
        if text == "(":
            function = {}
            while self.peek() != ")":
                key = self.value()
                self.take(":>")
                function[str(key)] = self.value()
                if self.peek() == "@@":
                    self.take()
            self.take(")")
            return function
        raise ValueError(f"unexpected {text!r}")


def parse(text: str) -> Any:
    parser = Parser(text)
    value = parser.value()
    if parser.peek() is not None:
        raise ValueError(f"extra text after a value: {parser.peek()!r}")
    return value


def parse_or_text(text: str) -> Any:
    """A checker can print a set that it did not expand, such as `{1} \\X {2}`. Keep that text."""
    try:
        return parse(text)
    except (ValueError, IndexError):
        return text


def parse_state(text: str) -> dict[str, Any]:
    """Parse one TLC state: `/\\ x = 1` per variable, or `x = 1` when there is one variable."""
    state, current = {}, None
    for line in text.splitlines():
        match = re.match(r"^(?:/\\ )?([A-Za-z_][A-Za-z0-9_]*) = (.*)$", line)
        if match and (line.startswith("/\\ ") or not state):
            current = match.group(1)
            state[current] = match.group(2)
        elif current is not None:
            state[current] += "\n" + line
    return {name: parse_or_text(value) for name, value in state.items()}
