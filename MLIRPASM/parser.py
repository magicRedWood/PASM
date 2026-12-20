# -*- coding: utf-8 -*-
"""
PASM 文本 → MLIR 风格 IR 的解析器。

复用原始 pasm.py 的词法（TOKEN_RE），语法分析改为构建 Operation 树：
  - csu {...}         → pasm.csu（region op）
  - @block name(...)   → pasm.block（function-like region op）
  - set / cp / OP ...  → pasm.set / pasm.cp / pasm.op ...
  - @order_auto(true)  → pasm.csu 的 order_auto 属性
"""

import re
from dataclasses import dataclass
from typing import Any, List, Optional, Tuple

from ir import ArrayAttr, BoolAttr, IntAttr, Operation, RegionAttr, StrAttr, make_region
from pasm_dialect import op


TOKEN_RE = re.compile(r"""
    (?P<ws>\s+)
  | (?P<comment>;[^\n]*)
  | (?P<hex>0x[0-9a-fA-F]+)
  | (?P<float>\d+\.\d+)
  | (?P<int>\d+)
  | (?P<ident>[A-Za-z_][A-Za-z0-9_]*)
  | (?P<punct>@@|\.REDUCE\.OP|\.PARALLEL\.OP|\.OP|->|[@.\[\]{}(),=:+])
""", re.VERBOSE)


@dataclass
class Tok:
    kind: str
    val: str
    line: int


@dataclass
class Annotation:
    name: str
    args: List[Any]


def lex(src: str) -> List[Tok]:
    toks: List[Tok] = []
    line = 1
    i, n = 0, len(src)
    while i < n:
        m = TOKEN_RE.match(src, i)
        if not m:
            raise SyntaxError(f"line {line}: bad char {src[i]!r}")
        kind = m.lastgroup
        val = m.group()
        i = m.end()
        if kind == "ws":
            line += val.count("\n")
            continue
        if kind == "comment":
            continue
        toks.append(Tok(kind, val, line))
    toks.append(Tok("eof", "", line))
    return toks


SELF = "self"  # self 核号标记


class Parser:
    def __init__(self, toks: List[Tok]):
        self.toks = toks
        self.i = 0
        self.blocks: dict = {}  # block name -> pasm.block op（用于 call 解析）

    # ---- 基本 ----
    def peek(self) -> Tok:
        return self.toks[self.i]

    def next(self) -> Tok:
        t = self.toks[self.i]
        self.i += 1
        return t

    def expect(self, kind: str, val: Optional[str] = None) -> Tok:
        t = self.next()
        if t.kind != kind or (val is not None and t.val != val):
            raise SyntaxError(f"line {t.line}: expected {val or kind!r}, got {t.val!r}")
        return t

    def accept(self, kind: str, val: Optional[str] = None) -> Optional[Tok]:
        t = self.peek()
        if t.kind == kind and (val is None or t.val == val):
            return self.next()
        return None

    # ---- 顶层 ----
    def parse_module(self) -> Operation:
        module = Operation("pasm.module")
        region = make_region([])
        module.regions = [region]
        attrs: dict = {}
        while self.peek().kind != "eof":
            t = self.peek()
            if t.kind == "punct" and t.val == "@@":
                self.next()
                name = self.expect("ident").val
                args = []
                if self.accept("punct", "("):
                    args = self.parse_arg_list()
                    self.expect("punct", ")")
                if name == "cores" and args:
                    attrs["cores"] = args[0]
            elif t.kind == "punct" and t.val == "@":
                nxt = self.toks[self.i + 1]
                if nxt.kind == "ident" and nxt.val == "block":
                    self.next()
                    self.expect("ident", "block")
                    blk = self.parse_block()
                    region.body.append(blk)
                    self.blocks[blk.attr_value("name")] = blk
                else:
                    csu = self.parse_csu()
                    region.body.append(csu)
            elif t.kind == "ident" and t.val == "csu":
                region.body.append(self.parse_csu())
            else:
                raise SyntaxError(f"line {t.line}: unexpected top-level {t.val!r}")
        if "cores" in attrs:
            module.attrs["cores"] = IntAttr(attrs["cores"])
        return module

    # ---- csu / block ----
    def parse_csu(self) -> Operation:
        annots = []
        while self.peek().kind == "punct" and self.peek().val == "@":
            annots.append(self.parse_annotation())
        self.expect("ident", "csu")
        name = None
        if self.peek().kind == "ident":
            name = self.next().val
        self.accept("punct", ":")
        self.expect("punct", "{")
        stmts = []
        labels = {}
        while not self.accept("punct", "}"):
            if (self.peek().kind == "ident"
                    and self.toks[self.i + 1].kind == "punct"
                    and self.toks[self.i + 1].val == ":"):
                lbl = self.next().val
                self.next()
                labels[lbl] = len(stmts)
                continue
            stmts.append(self.parse_stmt())
        # 后置标注：@start_at_offset(M) 紧跟 '}' 之后
        while (self.peek().kind == "punct" and self.peek().val == "@"
               and self.toks[self.i + 1].kind == "ident"
               and self.toks[self.i + 1].val == "start_at_offset"):
            annots.append(self.parse_annotation())
        self.accept("punct", ";")
        csu = op("csu", name=name or "")
        order_auto = any(a.name == "order_auto" for a in annots)
        if order_auto:
            csu.attrs["order_auto"] = BoolAttr(True)
        for a in annots:
            if a.name == "task_tick_count" and a.args:
                csu.attrs["task_tick_count"] = IntAttr(a.args[0])
            if a.name == "start_at_offset" and a.args:
                csu.attrs["start_at_offset"] = IntAttr(a.args[0])
        csu.regions = [make_region(stmts)]
        if labels:
            csu.attrs["labels"] = labels  # label 名 -> 指令索引（dict，供 JMP 解析）
        return csu

    def parse_block(self) -> Operation:
        name = self.expect("ident").val
        params, outs = [], []
        if self.accept("punct", "("):
            if not self.accept("punct", ")"):
                params, outs = self.parse_params()
                self.expect("punct", ")")
        self.expect("punct", "{")
        stmts = []
        while not self.accept("punct", "}"):
            stmts.append(self.parse_stmt())
        blk = op("block", name=name)
        blk.attrs["params"] = ArrayAttr(tuple(StrAttr(p) for p in params))
        blk.attrs["outs"] = ArrayAttr(tuple(StrAttr(o) for o in outs))
        blk.regions = [make_region(stmts)]
        return blk

    def parse_params(self) -> Tuple[List[str], List[str]]:
        params, outs = [], []
        while True:
            direction = "in"
            if self.peek().kind == "ident" and self.peek().val in ("in", "out"):
                direction = self.next().val
            name = self.expect("ident").val
            params.append(name)
            if direction == "out":
                outs.append(name)
            if not self.accept("punct", ","):
                break
        return params, outs

    # ---- 语句 ----
    def parse_stmt(self) -> Operation:
        if (self.peek().kind == "punct" and self.peek().val == "@"
                and self.toks[self.i + 1].kind == "ident"
                and self.toks[self.i + 1].val in self.blocks):
            self.next()
            name = self.next().val
            args = []
            if self.accept("punct", "("):
                args = self.parse_arg_list()
                self.expect("punct", ")")
            return op("call", name=name, args=tuple(args))
        # 指令级标注：暂存（除 order_auto 外，其余忽略，保留给后端）
        while self.peek().kind == "punct" and self.peek().val == "@":
            self.parse_annotation()
        t = self.peek()
        if t.kind != "ident":
            raise SyntaxError(f"line {t.line}: unexpected {t.val!r}")
        kw = t.val
        if kw == "set":
            return self.parse_set()
        if kw == "cp":
            return self.parse_cp()
        if kw == "CPU":
            return self.parse_op_family()
        if kw == "JMP":
            self.next()
            return op("jmp", label=self.expect("ident").val)
        if kw in ("BEZ", "BNEZ"):
            self.next()
            r = self.parse_region()
            lbl = self.expect("ident").val
            return op(kw.lower(), region=r, label=lbl)
        if kw == "FAA":
            self.next()
            return op("faa", r1=self.parse_region(), r2=self.parse_region())
        if kw == "CAS":
            self.next()
            return op("cas", r1=self.parse_region(), r2=self.parse_region(), r3=self.parse_region())
        if kw == "BARRIER":
            self.next()
            return op("barrier")
        if kw == "NEXT":
            self.next()
            return op("next", name=self.expect("ident").val)
        if kw == "HALT":
            self.next()
            return op("halt")
        raise SyntaxError(f"line {t.line}: unknown stmt {kw}")

    def parse_set(self) -> Operation:
        self.expect("ident", "set")
        t = self.peek()
        if t.kind == "ident" and t.val == "SM":
            self.next()
            self.expect("punct", "[")
            addr = self.parse_imm()
            self.expect("punct", "]")
            val = self.parse_value()
            return op("set", target=RegionAttr(addr, 1), value=val)
        raise SyntaxError(f"line {t.line}: set target must be SM")

    def parse_cp(self) -> Operation:
        self.expect("ident", "cp")
        src = self.parse_region()
        dst = self.parse_region()
        return op("cp", src=src, dst=dst)

    def parse_op_family(self) -> Operation:
        self.expect("ident", "CPU")
        self.expect("punct", "[")
        cpu = self.parse_cpu()
        self.expect("punct", "]")
        t = self.peek()
        if t.kind == "punct" and t.val == ".OP":
            self.next()
            return self.parse_op_tail(cpu)
        if t.kind == "punct" and t.val == ".PARALLEL.OP":
            self.next()
            return self.parse_parallel_tail(cpu)
        if t.kind == "punct" and t.val == ".REDUCE.OP":
            self.next()
            return self.parse_reduce_tail(cpu)
        raise SyntaxError(f"line {t.line}: expected .OP / .PARALLEL.OP / .REDUCE.OP")

    def parse_op_tail(self, cpu) -> Operation:
        self.expect("punct", "[")
        name = self.expect("ident").val
        unary = name.upper() in {"ITOF", "FTOI", "NOT", "NEG", "ABS", "POPC", "CLZ"}
        self.expect("punct", "]")
        a = self.parse_operand(cpu)
        if unary:
            dst = self.parse_operand(cpu)
            return op("op", cpu=cpu, opcode=name, src=a, dst=dst)
        b = self.parse_operand(cpu)
        c = self.parse_operand(cpu)
        return op("op", cpu=cpu, opcode=name, a=a, b=b, c=c)

    def parse_parallel_tail(self, cpu) -> Operation:
        self.expect("punct", "[")
        opname = self.expect("ident").val
        self.expect("punct", "(")
        w1 = self.expect("ident").val
        self.expect("punct", ",")
        w2 = self.expect("ident").val
        self.expect("punct", "->")
        wo = self.expect("ident").val
        self.expect("punct", ")")
        self.expect("punct", ",")
        self.expect("ident", "count")
        self.expect("punct", "=")
        count = self.parse_imm()
        self.expect("punct", "]")
        a = self.parse_operand(cpu)
        b = self.parse_operand(cpu)
        c = self.parse_operand(cpu)
        return op("parallel", cpu=cpu, opname=opname, w1=w1, w2=w2, wo=wo,
                  count=count, a=a, b=b, c=c)

    def parse_reduce_tail(self, cpu) -> Operation:
        self.expect("punct", "[")
        opname = self.expect("ident").val
        self.expect("punct", "(")
        win = self.expect("ident").val
        self.expect("punct", "->")
        wacc = self.expect("ident").val
        self.expect("punct", ")")
        self.expect("punct", ",")
        self.expect("ident", "count")
        self.expect("punct", "=")
        count = self.parse_imm()
        init = None
        if self.accept("punct", ","):
            self.expect("ident", "init")
            self.expect("punct", "=")
            init = self.parse_imm()
        self.expect("punct", "]")
        src = self.parse_operand(cpu)
        dst = self.parse_operand(cpu)
        return op("reduce", cpu=cpu, opname=opname, win=win, wacc=wacc,
                  count=count, init=init, src=src, dst=dst)

    # ---- 操作数 / 区域 ----
    def parse_operand(self, current_cpu) -> RegionAttr:
        return self.parse_sm_region()

    def parse_region(self) -> RegionAttr:
        return self.parse_sm_region()

    def parse_sm_region(self) -> RegionAttr:
        self.expect("ident", "SM")
        self.expect("punct", "[")
        start, self_off = self.parse_addr()
        self.expect("punct", ",")
        length = self.parse_named("len")
        self.expect("punct", "]")
        return RegionAttr(start, length, self_off)

    def parse_named(self, name: str) -> int:
        self.expect("ident", name)
        self.expect("punct", "=")
        return self.parse_imm()

    def parse_addr(self) -> Tuple[Any, bool]:
        """地址：start=imm | start=ident | start=imm+self | start=ident+self。"""
        self.expect("ident", "start")
        self.expect("punct", "=")
        start = self.parse_imm_or_ident()
        self_off = False
        if self.accept("punct", "+"):
            self.expect("ident", "self")
            self_off = True
        return start, self_off

    def parse_cpu(self) -> Any:
        t = self.peek()
        if t.kind == "ident" and t.val == "self":
            self.next()
            return SELF
        return self.parse_imm()

    def parse_imm_or_ident(self) -> Any:
        t = self.peek()
        if t.kind in ("int", "hex"):
            return self.parse_imm()
        if t.kind == "ident":
            return self.next().val
        raise SyntaxError(f"line {t.line}: expected imm or ident")

    def parse_imm(self) -> int:
        t = self.next()
        if t.kind == "int":
            return int(t.val)
        if t.kind == "hex":
            return int(t.val, 16)
        raise SyntaxError(f"line {t.line}: expected imm, got {t.val!r}")

    def parse_value(self) -> Any:
        t = self.peek()
        if t.kind == "int":
            return self.parse_imm()
        if t.kind == "hex":
            return self.parse_imm()
        if t.kind == "float":
            self.next()
            return float(t.val)
        raise SyntaxError(f"line {t.line}: bad value {t.val!r}")

    # ---- 标注 / 参数 ----
    def parse_annotation(self) -> Any:
        self.expect("punct", "@")
        name = self.expect("ident").val
        args = []
        if self.accept("punct", "("):
            args = self.parse_arg_list()
            self.expect("punct", ")")
        return Annotation(name, args)

    def parse_arg_list(self) -> List[Any]:
        args = [self.parse_arg()]
        while self.accept("punct", ","):
            args.append(self.parse_arg())
        return args

    def parse_arg(self) -> Any:
        t = self.peek()
        if t.kind == "ident":
            return self.next().val
        if t.kind in ("int", "hex"):
            return self.parse_imm()
        if t.kind == "float":
            self.next()
            return float(t.val)
        raise SyntaxError(f"line {t.line}: bad annotation arg {t.val!r}")


def parse(src: str) -> Operation:
    """解析 PASM 文本为 pasm.module op。"""
    return Parser(lex(src)).parse_module()