# -*- coding: utf-8 -*-
"""Tiny WebAssembly interpreter for the ~400 byte key mixer FlixCloud embeds (new constants on every page).

shortcut: integer ops only, no imports or tables; an unknown opcode raises ValueError, add it here then.
"""

from __future__ import annotations

import struct

_MASK = 0xFFFFFFFF
_MAX_STEPS = 200000


def _signed(value):
    return value - (1 << 32) if value & 0x80000000 else value


_BINARY = {
    0x46: lambda a, b: int(a == b),
    0x47: lambda a, b: int(a != b),
    0x48: lambda a, b: int(_signed(a) < _signed(b)),
    0x49: lambda a, b: int(a < b),
    0x4A: lambda a, b: int(_signed(a) > _signed(b)),
    0x4B: lambda a, b: int(a > b),
    0x4C: lambda a, b: int(_signed(a) <= _signed(b)),
    0x4D: lambda a, b: int(a <= b),
    0x4E: lambda a, b: int(_signed(a) >= _signed(b)),
    0x4F: lambda a, b: int(a >= b),
    0x6A: lambda a, b: a + b,
    0x6B: lambda a, b: a - b,
    0x6C: lambda a, b: a * b,
    0x6E: lambda a, b: a // b,
    0x70: lambda a, b: a % b,
    0x71: lambda a, b: a & b,
    0x72: lambda a, b: a | b,
    0x73: lambda a, b: a ^ b,
    0x74: lambda a, b: a << (b & 31),
    0x75: lambda a, b: _signed(a) >> (b & 31),
    0x76: lambda a, b: a >> (b & 31),
    0x77: lambda a, b: (a << (b & 31)) | (a >> (32 - (b & 31))),
    0x78: lambda a, b: (a >> (b & 31)) | (a << (32 - (b & 31))),
}
_LOADS = {0x28: "<I", 0x2C: "<b", 0x2D: "<B", 0x2E: "<h", 0x2F: "<H"}
_STORES = {0x36: 4, 0x3A: 1, 0x3B: 2}
_BLOCKS = (0x02, 0x03, 0x04)


class _Reader:
    def __init__(self, data):
        self.data = data
        self.pos = 0

    def byte(self):
        self.pos += 1
        return self.data[self.pos - 1]

    def take(self, size):
        self.pos += size
        return self.data[self.pos - size : self.pos]

    def uint(self):
        result = shift = 0
        while True:
            value = self.byte()
            result |= (value & 0x7F) << shift
            shift += 7
            if not value & 0x80:
                return result

    def sint(self):
        result = shift = 0
        while True:
            value = self.byte()
            result |= (value & 0x7F) << shift
            shift += 7
            if not value & 0x80:
                return (result - (1 << shift) if value & 0x40 else result) & _MASK


def _decode(reader, end):
    """Instruction list of (opcode, argument); blocks also get the index of their else/end."""
    code, jumps, open_blocks = [], {}, []
    while reader.pos < end:
        op, arg = reader.byte(), None
        if op in _BLOCKS:
            arg = reader.byte()
            open_blocks.append(len(code))
        elif op == 0x05:
            jumps[open_blocks[-1], "else"] = len(code)
        elif op == 0x0B:
            if open_blocks:
                jumps[open_blocks.pop(), "end"] = len(code)
        elif op in (0x0C, 0x0D, 0x10, 0x20, 0x21, 0x22, 0x23, 0x24):
            arg = reader.uint()
        elif op in _LOADS or op in _STORES:
            reader.uint()
            arg = reader.uint()
        elif op == 0x41:
            arg = reader.sint()
        elif op not in _BINARY and op not in (0x01, 0x0F, 0x1A, 0x1B, 0x45):
            raise ValueError(f"wasm: unsupported opcode 0x{op:02x}")
        code.append((op, arg))
    return code, jumps


class Module:
    def __init__(self, data):
        if data[:4] != b"\0asm":
            raise ValueError("wasm: not a module")
        self.memory = bytearray(65536)
        self.globals, self.exports = [], {}
        self._types, self._signatures, self._bodies = [], [], []
        self._steps = 0
        reader = _Reader(data)
        reader.pos = 8
        while reader.pos < len(data):
            section, size = reader.byte(), reader.uint()
            end = reader.pos + size
            if section in (1, 3, 6, 7, 10, 11):
                for _ in range(reader.uint()):
                    getattr(self, f"_section_{section}")(reader)
            reader.pos = end

    def _section_1(self, reader):
        reader.byte()
        params = len(reader.take(reader.uint()))
        self._types.append((params, len(reader.take(reader.uint()))))

    def _section_3(self, reader):
        self._signatures.append(self._types[reader.uint()])

    def _constant(self, reader):
        if reader.byte() != 0x41:
            raise ValueError("wasm: unsupported constant")
        value = reader.sint()
        reader.byte()
        return value

    def _section_6(self, reader):
        reader.take(2)
        self.globals.append(self._constant(reader))

    def _section_7(self, reader):
        name = reader.take(reader.uint()).decode("utf-8")
        kind, index = reader.byte(), reader.uint()
        if kind == 0:
            self.exports[name] = index

    def _section_10(self, reader):
        size = reader.uint()
        end = reader.pos + size
        extra_locals = 0
        for _ in range(reader.uint()):
            extra_locals += reader.uint()
            reader.byte()
        self._bodies.append((extra_locals, _decode(reader, end)))

    def _section_11(self, reader):
        if reader.uint() != 0:
            raise ValueError("wasm: unsupported data segment")
        offset = self._constant(reader)
        content = reader.take(reader.uint())
        self.memory[offset : offset + len(content)] = content

    def call(self, name, *args):
        return self._run(self.exports[name], [arg & _MASK for arg in args])

    def _run(self, index, args):
        extra_locals, (code, jumps) = self._bodies[index]
        params, results = self._signatures[index]
        slots = args + [0] * extra_locals
        stack, labels, pos = [], [], 0
        while pos < len(code):
            self._steps += 1
            if self._steps > _MAX_STEPS:
                raise ValueError("wasm: ran too long")
            op, arg = code[pos]
            pos += 1
            if op in _BINARY:
                right, left = stack.pop(), stack.pop()
                stack.append(_BINARY[op](left, right) & _MASK)
            elif op == 0x20:
                stack.append(slots[arg])
            elif op == 0x21:
                slots[arg] = stack.pop()
            elif op == 0x22:
                slots[arg] = stack[-1]
            elif op == 0x23:
                stack.append(self.globals[arg])
            elif op == 0x24:
                self.globals[arg] = stack.pop()
            elif op == 0x41:
                stack.append(arg)
            elif op == 0x45:
                stack.append(int(stack.pop() == 0))
            elif op in _LOADS:
                stack.append(struct.unpack_from(_LOADS[op], self.memory, stack.pop() + arg)[0] & _MASK)
            elif op in _STORES:
                value, address, size = stack.pop(), stack.pop() + arg, _STORES[op]
                if address + size > len(self.memory):
                    raise ValueError("wasm: write outside memory")
                self.memory[address : address + size] = value.to_bytes(4, "little")[:size]
            elif op in _BLOCKS:
                start = pos - 1
                if op != 0x04 or stack.pop():
                    labels.append(start)
                elif (start, "else") in jumps:
                    labels.append(start)
                    pos = jumps[start, "else"] + 1
                else:
                    pos = jumps[start, "end"] + 1
            elif op == 0x05:
                pos = jumps[labels.pop(), "end"] + 1
            elif op == 0x0B:
                if labels:
                    labels.pop()
            elif op in (0x0C, 0x0D):
                if op == 0x0D and not stack.pop():
                    continue
                if arg >= len(labels):
                    break
                del labels[len(labels) - arg :]
                target = labels[-1]
                if code[target][0] == 0x03:
                    pos = target + 1
                else:
                    labels.pop()
                    pos = jumps[target, "end"] + 1
            elif op == 0x0F:
                break
            elif op == 0x10:
                count = self._signatures[arg][0]
                call_args = stack[len(stack) - count :]
                del stack[len(stack) - count :]
                value = self._run(arg, call_args)
                if value is not None:
                    stack.append(value)
            elif op == 0x1A:
                stack.pop()
            elif op == 0x1B:
                condition, second = stack.pop(), stack.pop()
                if not condition:
                    stack[-1] = second
        return stack[-1] if results else None
