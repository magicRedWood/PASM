#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
PASM —— 并行汇编语言解释器（v2）

依据 doc/PASM.ts 更新，在「最小图灵完备版」基础上新增：
  * 并行指令    PARALLEL.OP[OP(w1,w2->wo),count=N] a b c
  * 标注语法    @name(args)（指令级）/ @@name(args)（文件级）
  * 分号注释    ; 到行尾
  * 服务契约    @task_tick_count(N)（完成服务 N 个时隙；时隙 = 基准时钟节拍 = 1ps）
  * csu 语法   csu[:]{...};  （名字 / 冒号 / 结尾分号均可省略）
  * 单一共享内存 SM（无 CPU 私有内存，核号仅通过 self 地址偏移表达）

运行：python pasm.py <file.pasm> [entry_csu]
"""

import sys
import re
import struct
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

WORD_BITS = 32
WORD_MASK = (1 << WORD_BITS) - 1

WIDTH_BITS = {"BYTE": 8, "WORD": 16, "DWORD": 32, "QWORD": 64, "F32": 32}
WIDTH_MASK = {k: (1 << v) - 1 for k, v in WIDTH_BITS.items()}
SLOT_PS = 1   # 一个时隙 = 一个基准时钟节拍，暂定为 1ps（服务契约时间粒度）
PRIVATE_BASE = 0x100000           # 宏私有临时区起始地址（高地址区，避免与用户 SM 冲突）

# 一元操作码：读一个输入、写一个输出，采用二元形式 OP[op] src dst
UNARY_OPS = {"ITOF", "FTOI", "NOT", "NEG", "ABS", "POPC", "CLZ"}

# 浮点操作码：输入为 f32 位模式；比较类输出整数 0/1
FLOAT_OPS = {"FADD", "FSUB", "FMUL", "FDIV", "FMIN", "FMAX",
             "FEQ", "FNE", "FLT", "FLE", "FGT", "FGE"}
FLOAT_CMP_OPS = {"FEQ", "FNE", "FLT", "FLE", "FGT", "FGE"}

# 浮点归约算子的单位元（f32 位模式）
FLOAT_IDENTITY = {
    "FSUM": 0x00000000,   # 0.0
    "FPROD": 0x3F800000,  # 1.0
    "FMIN": 0x7F800000,   # +inf
    "FMAX": 0xFF800000,   # -inf
}


def default_binary_sig(opname: str) -> Tuple[str, str, str]:
    """二元 OP 缺省位宽签名：浮点比较输出整数 0/1，浮点算术输出 f32。"""
    n = opname.upper()
    if n in FLOAT_CMP_OPS:
        return ("F32", "F32", "DWORD")
    if n in FLOAT_OPS:
        return ("F32", "F32", "F32")
    return ("DWORD", "DWORD", "DWORD")


def default_unary_sig(opname: str) -> Tuple[str, str]:
    """一元 OP 缺省位宽签名：ITOF 是 DWORD->F32，FTOI 是 F32->DWORD。"""
    n = opname.upper()
    if n == "ITOF":
        return ("DWORD", "F32")
    if n == "FTOI":
        return ("F32", "DWORD")
    return ("DWORD", "DWORD")


def _f32(bits: int) -> float:
    """f32 位模式 -> Python float。"""
    return struct.unpack("<f", struct.pack("<I", bits & WORD_MASK))[0]


def _fb(x: float) -> int:
    """Python float -> f32 位模式。"""
    return struct.unpack("<I", struct.pack("<f", x))[0]


# ---------------------------------------------------------------------------
# 1. 词法分析
# ---------------------------------------------------------------------------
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
            continue  # 分号注释，直接丢弃
        toks.append(Tok(kind, val, line))
    toks.append(Tok("eof", "", line))
    return toks


# ---------------------------------------------------------------------------
# 2. AST
# ---------------------------------------------------------------------------
@dataclass
class Annotation:
    name: str
    args: List[Any] = field(default_factory=list)


@dataclass
class Region:
    start: Any            # 起始地址（int 或块参数名 str）
    length: int
    self_off: bool = False   # 地址是否含 +self（核号偏移）


@dataclass
class Stmt:
    kind: str
    args: tuple = ()
    annots: List[Annotation] = field(default_factory=list)


@dataclass
class CSU:
    name: str
    stmts: List[Stmt] = field(default_factory=list)        # compute 子块
    copy_stmts: List[Stmt] = field(default_factory=list)   # copy 子块
    io_stmts: List[Stmt] = field(default_factory=list)     # io 子块
    labels: Dict[str, int] = field(default_factory=dict)
    annots: List[Annotation] = field(default_factory=list)
    task_tick_count: Optional[int] = None   # @task_tick_count(N)：完成服务 N 个时隙（缺省 1）
    start_at_offset: Optional[int] = None   # @start_at_offset(M)：起始时间偏移 M 个时隙（后置标注，缺省 0）
    inputs: List[Region] = field(default_factory=list)    # in 声明：输入存储块（服务消费的数据）
    outputs: List[Region] = field(default_factory=list)   # out 声明：输出存储块（服务产出的数据）

    def sub_units(self):
        """按执行顺序返回三个子块：compute → copy → io。"""
        return (self.stmts, self.copy_stmts, self.io_stmts)

    def task_period(self) -> int:
        """服务周期（时隙数）：@task_tick_count(N) 标注的 N，缺省 1 个时隙。"""
        return self.task_tick_count if self.task_tick_count else 1

    def start_offset(self) -> int:
        """起始时间偏移（时隙数）：@start_at_offset(M) 标注的 M，缺省 0。"""
        return self.start_at_offset if self.start_at_offset else 0


@dataclass
class Block:
    name: str
    params: List[str]       # 参数名（in + out，保持顺序）
    outs: List[str]         # 输出参数名
    stmts: List[Stmt]
    privates: Dict[str, int] = field(default_factory=dict)  # 私有临时区名 -> size


@dataclass
class Program:
    file_annots: List[Annotation] = field(default_factory=list)
    num_cores: Optional[int] = None
    blocks: Dict[str, Block] = field(default_factory=dict)
    csus: List[CSU] = field(default_factory=list)
    order: List[str] = field(default_factory=list)

    def by_name(self) -> Dict[str, CSU]:
        return {b.name: b for b in self.csus}


# ---------------------------------------------------------------------------
# 3. 语法分析
# ---------------------------------------------------------------------------
class Parser:
    def __init__(self, toks: List[Tok]):
        self.toks = toks
        self.i = 0
        self.blocks: Dict[str, Block] = {}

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
    def parse_program(self) -> Program:
        prog = Program()
        idx = 0
        while self.peek().kind != "eof":
            t = self.peek()
            if t.kind == "punct" and t.val == "@@":
                prog.file_annots.append(self.parse_annotation(file_level=True))
            elif t.kind == "ident" and t.val == "csu":
                csu = self.parse_csu(idx)
                prog.csus.append(csu)
                idx += 1
            elif t.kind == "punct" and t.val == "@":
                # 区分 @macro 定义与 @annot* csu 前缀标注
                nxt = self.toks[self.i + 1]
                if nxt.kind == "ident" and nxt.val == "macro":
                    self.next()
                    self.expect("ident", "macro")
                    blk = self.parse_block()
                    self.blocks[blk.name] = blk
                else:
                    annots: List[Annotation] = []
                    while self.peek().kind == "punct" and self.peek().val == "@":
                        annots.append(self.parse_annotation(file_level=False))
                    csu = self.parse_csu(idx)
                    csu.annots = annots + csu.annots
                    prog.csus.append(csu)
                    idx += 1
            else:
                raise SyntaxError(f"line {t.line}: unexpected top-level {t.val!r}")
        for a in prog.file_annots:
            if a.name == "cores" and a.args:
                prog.num_cores = int(a.args[0])
        prog.order = [b.name for b in prog.csus]
        prog.blocks = self.blocks
        for csu in prog.csus:
            for a in csu.annots:
                if a.name == "task_tick_count" and a.args:
                    csu.task_tick_count = int(a.args[0])
                if a.name == "start_at_offset" and a.args:
                    csu.start_at_offset = int(a.args[0])
        return prog

    def parse_block(self) -> Block:
        """解析宏定义：name([in|out] params) { [@private name=size] stmts }。"""
        name = self.expect("ident").val
        params: List[str] = []
        outs: List[str] = []
        if self.accept("punct", "("):
            if not self.accept("punct", ")"):
                params, outs = self.parse_params()
                self.expect("punct", ")")
        self.expect("punct", "{")
        stmts: List[Stmt] = []
        privates: Dict[str, int] = {}
        while not self.accept("punct", "}"):
            # 私有临时区声明：@private name = size
            if (self.peek().kind == "punct" and self.peek().val == "@"
                    and self.toks[self.i + 1].kind == "ident"
                    and self.toks[self.i + 1].val == "private"):
                self.next()  # @
                self.next()  # private
                pname = self.expect("ident").val
                self.expect("punct", "=")
                psize = self.parse_imm()
                privates[pname] = psize
                continue
            stmts.append(self.parse_stmt())
        return Block(name, params, outs, stmts, privates)

    def parse_params(self) -> Tuple[List[str], List[str]]:
        """解析块参数列表：[(in|out) name, ...]，返回 (参数名, 输出参数名)。"""
        params: List[str] = []
        outs: List[str] = []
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

    def parse_annotation(self, file_level: bool) -> Annotation:
        self.expect("punct", "@@" if file_level else "@")
        name = self.expect("ident").val
        args: List[Any] = []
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
            return float(self.next().val)
        raise SyntaxError(f"line {t.line}: bad annotation arg {t.val!r}")

    def parse_csu(self, idx: int) -> CSU:
        self.expect("ident", "csu")
        name = None
        if self.peek().kind == "ident":
            name = self.next().val
        name = name or f"csu{idx}"
        self.accept("punct", ":")            # 可选冒号
        self.expect("punct", "{")
        csu = CSU(name)
        self._parse_csu_statements(csu, csu.stmts)
        # 后置标注：仅 @start_at_offset(M) 紧跟 '}' 之后
        while (self.peek().kind == "punct" and self.peek().val == "@"
               and self.toks[self.i + 1].kind == "ident"
               and self.toks[self.i + 1].val == "start_at_offset"):
            csu.annots.append(self.parse_annotation(file_level=False))
        self.accept("punct", ";")            # 可选结尾分号
        return csu

    def _parse_csu_statements(self, csu: CSU, target: List[Stmt]) -> None:
        """解析语句直到 '}'。子块关键字 compute/copy/io 切到对应目标列表递归。"""
        while not self.accept("punct", "}"):
            t = self.peek()
            if t.kind == "ident" and t.val in ("compute", "copy", "io"):
                kw = self.next().val
                self.expect("punct", "{")
                subtarget = {"compute": csu.stmts,
                             "copy": csu.copy_stmts,
                             "io": csu.io_stmts}[kw]
                self._parse_csu_statements(csu, subtarget)
                continue
            # in / out 声明：输入 / 输出存储块（SM 区间列表，服务契约的接口部分）
            if t.kind == "ident" and t.val in ("in", "out"):
                kw = self.next().val
                self.expect("punct", "{")
                regions: List[Region] = []
                while not self.accept("punct", "}"):
                    regions.append(self.parse_sm_region())
                (csu.inputs if kw == "in" else csu.outputs).extend(regions)
                continue
            # 标签：IDENT ':'（记录在当前目标列表中的位置）
            if (self.peek().kind == "ident"
                    and self.toks[self.i + 1].kind == "punct"
                    and self.toks[self.i + 1].val == ":"):
                label = self.next().val
                self.next()  # ':'
                csu.labels[label] = len(target)
                continue
            target.append(self.parse_stmt())

    # ---- 语句 ----
    def parse_stmt(self) -> Stmt:
        # 宏调用：@name(args)
        if (self.peek().kind == "punct" and self.peek().val == "@"
                and self.toks[self.i + 1].kind == "ident"
                and self.toks[self.i + 1].val in self.blocks):
            self.next()  # @
            name = self.next().val
            args: List[Any] = []
            if self.accept("punct", "("):
                args = self.parse_arg_list()
                self.expect("punct", ")")
            return Stmt("BLOCK_CALL", (name, tuple(args)))
        annots: List[Annotation] = []
        while self.peek().kind == "punct" and self.peek().val == "@":
            annots.append(self.parse_annotation(file_level=False))
        t = self.peek()
        if t.kind != "ident":
            raise SyntaxError(f"line {t.line}: unexpected {t.val!r}")
        kw = t.val
        if kw == "set":
            s = self.parse_set()
        elif kw == "cp":
            s = self.parse_cp()
        elif kw == "OP":
            self.next()
            s = self.parse_op_tail()
        elif kw == "PARALLEL":
            self.next()
            self.expect("punct", ".OP")
            s = self.parse_parallel_tail()
        elif kw == "REDUCE":
            self.next()
            self.expect("punct", ".OP")
            s = self.parse_reduce_tail()
        elif kw == "JMP":
            self.next()
            s = Stmt("JMP", (self.expect("ident").val,))
        elif kw in ("BEZ", "BNEZ"):
            self.next()
            reg = self.parse_region()
            lbl = self.expect("ident").val
            s = Stmt(kw, (reg, lbl))
        elif kw == "FAA":
            self.next()
            s = Stmt("FAA", (self.parse_region(), self.parse_region()))
        elif kw == "CAS":
            self.next()
            s = Stmt("CAS", (self.parse_region(), self.parse_region(), self.parse_region()))
        elif kw == "BARRIER":
            self.next()
            s = Stmt("BARRIER")
        elif kw == "NEXT":
            self.next()
            s = Stmt("NEXT", (self.expect("ident").val,))
        elif kw == "HALT":
            self.next()
            s = Stmt("HALT")
        else:
            raise SyntaxError(f"line {t.line}: unknown stmt {kw}")
        s.annots = annots
        return s

    def parse_set(self) -> Stmt:
        self.expect("ident", "set")
        t = self.peek()
        if t.kind == "ident" and t.val == "SM":
            self.next()
            self.expect("punct", "[")
            addr = self.parse_imm()
            self.expect("punct", "]")
            val = self.parse_value()
            return Stmt("SET_SM", (addr, val))
        raise SyntaxError(f"line {t.line}: set target must be SM, got {t.val!r}")

    def parse_cp(self) -> Stmt:
        self.expect("ident", "cp")
        src = self.parse_region()
        dst = self.parse_region()
        return Stmt("CP", (src, dst))

    def parse_op_tail(self) -> Stmt:
        self.expect("punct", "[")
        name = self.expect("ident").val
        unary = name.upper() in UNARY_OPS
        # 可选位宽签名：(w1,w2->wo) 二元 / (win->wo) 一元
        sig = None
        if self.accept("punct", "("):
            w1 = self.expect("ident").val
            if self.accept("punct", ","):
                w2 = self.expect("ident").val
                self.expect("punct", "->")
                wo = self.expect("ident").val
                sig = (w1, w2, wo)
            else:
                self.expect("punct", "->")
                wo = self.expect("ident").val
                sig = (w1, wo)
            self.expect("punct", ")")
            if unary and len(sig) == 3:
                raise SyntaxError(f"line {self.peek().line}: 一元操作 {name} 只能给 (win->wo) 签名")
            if not unary and len(sig) == 2:
                raise SyntaxError(f"line {self.peek().line}: 二元操作 {name} 只能给 (w1,w2->wo) 签名")
        self.expect("punct", "]")
        a = self.parse_operand()
        if unary:
            dst = self.parse_operand()
            if sig is None:
                sig = default_unary_sig(name)
            win, wo = sig
            return Stmt("OP", (name, win, wo, a, dst))
        b = self.parse_operand()
        c = self.parse_operand()
        if sig is None:
            sig = default_binary_sig(name)
        w1, w2, wo = sig
        return Stmt("OP", (name, w1, w2, wo, a, b, c))

    def parse_parallel_tail(self) -> Stmt:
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
        a = self.parse_operand()
        b = self.parse_operand()
        c = self.parse_operand()
        return Stmt("PARALLEL_OP", (opname, w1, w2, wo, count, a, b, c))

    def parse_reduce_tail(self) -> Stmt:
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
        src = self.parse_operand()
        dst = self.parse_operand()
        return Stmt("REDUCE_OP", (opname, win, wacc, count, init, src, dst))

    # ---- 操作数 ----
    def parse_operand(self) -> Region:
        return self.parse_sm_region()

    def parse_region(self) -> Region:
        return self.parse_sm_region()

    def parse_sm_region(self) -> Region:
        self.expect("ident", "SM")
        self.expect("punct", "[")
        start, self_off = self.parse_addr()
        self.expect("punct", ",")
        length = self.parse_named("len")
        self.expect("punct", "]")
        return Region(start, length, self_off)

    def parse_named(self, name: str) -> int:
        self.expect("ident", name)
        self.expect("punct", "=")
        return self.parse_imm()

    def parse_imm(self) -> int:
        t = self.next()
        if t.kind == "hex":
            return int(t.val, 16)
        if t.kind == "int":
            return int(t.val)
        raise SyntaxError(f"line {t.line}: expected immediate, got {t.val!r}")

    def parse_addr(self, name: str = "start") -> Tuple[Any, bool]:
        """解析地址：name=立即数|参数[+self]。返回 (基址, 是否含 self)。"""
        self.expect("ident", name)
        self.expect("punct", "=")
        if self.peek().kind == "ident":
            base: Any = self.next().val  # 块参数名
        else:
            base = self.parse_imm()
        if self.accept("punct", "+"):
            self.expect("ident", "self")
            return base, True
        return base, False


    def parse_value(self) -> int:
        """解析 set 的值：整数 / 十六进制 / 浮点字面量（浮点转 f32 位模式）。"""
        t = self.peek()
        if t.kind == "float":
            self.next()
            return _fb(float(t.val))
        return self.parse_imm()


# ---------------------------------------------------------------------------
# 4. 机器状态与执行
# ---------------------------------------------------------------------------
class Machine:
    def __init__(self, prog: Program):
        self.prog = prog
        self.csus = prog.by_name()
        self.order = prog.order
        self.sm: Dict[int, int] = {}
        self.barriers = 0
        self.halted = False

    def rd_sm(self, addr: int) -> int:
        return self.sm.get(addr, 0) & WORD_MASK

    def wr_sm(self, addr: int, v: int) -> None:
        self.sm[addr] = v & WORD_MASK

    def read_region(self, r: Region) -> List[int]:
        return [self.rd_sm(r.start + i) for i in range(r.length)]

    def write_region(self, r: Region, vals: List[int]) -> None:
        for i, v in enumerate(vals):
            self.wr_sm(r.start + i, v)

    # ---- 运算单元 ----
    def do_op(self, name: str, a: int, b: int) -> int:
        n = name.upper()
        if n == "ADD": return (a + b) & WORD_MASK
        if n == "SUB": return (a - b) & WORD_MASK
        if n == "MUL": return (a * b) & WORD_MASK
        if n == "DIV": return (a // b) & WORD_MASK if b else 0
        if n == "MOD": return (a % b) & WORD_MASK if b else 0
        if n == "AND": return a & b
        if n == "OR":  return a | b
        if n == "XOR": return a ^ b
        if n == "SHL": return (a << (b & 31)) & WORD_MASK
        if n == "SHR": return (a >> (b & 31)) & WORD_MASK
        if n == "LT": return 1 if a < b else 0
        if n == "LE": return 1 if a <= b else 0
        if n == "GT": return 1 if a > b else 0
        if n == "GE": return 1 if a >= b else 0
        if n == "EQ": return 1 if a == b else 0
        if n == "NE": return 1 if a != b else 0
        if n == "MIN": return a if a < b else b
        if n == "MAX": return a if a > b else b
        # ---- 浮点 f32：操作数 / 结果为 32 位 IEEE 754 位模式 ----
        if n == "FADD": return _fb(_f32(a) + _f32(b))
        if n == "FSUB": return _fb(_f32(a) - _f32(b))
        if n == "FMUL": return _fb(_f32(a) * _f32(b))
        if n == "FDIV":
            fa, fb = _f32(a), _f32(b)
            if fb != 0.0:
                return _fb(fa / fb)
            if fa == 0.0:
                return _fb(float("nan"))
            return _fb(float("inf") if fa > 0.0 else float("-inf"))
        if n == "FMIN": return _fb(min(_f32(a), _f32(b)))
        if n == "FMAX": return _fb(max(_f32(a), _f32(b)))
        if n == "FEQ": return 1 if _f32(a) == _f32(b) else 0
        if n == "FNE": return 1 if _f32(a) != _f32(b) else 0
        if n == "FLT": return 1 if _f32(a) < _f32(b) else 0
        if n == "FLE": return 1 if _f32(a) <= _f32(b) else 0
        if n == "FGT": return 1 if _f32(a) > _f32(b) else 0
        if n == "FGE": return 1 if _f32(a) >= _f32(b) else 0
        if n == "ITOF":  # int32（有符号）-> f32，忽略第二操作数
            return _fb(float(struct.unpack("<i", struct.pack("<I", a & WORD_MASK))[0]))
        if n == "FTOI":  # f32 -> int32（有符号，向零截断），忽略第二操作数
            x = _f32(a)
            try:
                signed = int(x)
            except (OverflowError, ValueError):
                signed = 0
            return struct.unpack("<I", struct.pack("<i", signed))[0] & WORD_MASK
        if n == "NOT": return (~a) & WORD_MASK
        if n == "NEG": return (-a) & WORD_MASK
        if n == "ABS":
            signed = struct.unpack("<i", struct.pack("<I", a & WORD_MASK))[0]
            return abs(signed) & WORD_MASK
        if n == "POPC": return bin(a & WORD_MASK).count("1")
        if n == "CLZ":
            v = a & WORD_MASK
            return 32 - v.bit_length() if v else 32
        raise RuntimeError(f"unknown op {name}")

    # ---- 执行 ----
    def run(self, entry: Optional[str] = None) -> None:
        cur = entry or (self.order[0] if self.order else None)
        while not self.halted and cur is not None:
            cur = self.run_csu(cur)

    def run_csu(self, name: str) -> Optional[str]:
        csu = self.csus[name]
        stmts = csu.stmts + csu.copy_stmts + csu.io_stmts
        pc = 0
        next_csu: Optional[str] = None
        while pc < len(stmts):
            s = stmts[pc]
            jumped = False
            k, a = s.kind, s.args

            if k == "SET_SM":
                self.wr_sm(a[0], a[1])
            elif k == "CP":
                src, dst = a
                self.write_region(dst, self.read_region(src))
            elif k == "OP":
                if len(a) == 5:  # 一元：args = (opn, win, wo, src, dst)
                    opn, win, wo, src, dst = a
                    mi = WIDTH_MASK.get(win.upper(), WORD_MASK)
                    mo = WIDTH_MASK.get(wo.upper(), WORD_MASK)
                    v = self.read_region(src)[0] & mi
                    self.write_region(dst, [self.do_op(opn, v, 0) & mo])
                else:  # 二元：args = (opn, w1, w2, wo, r1, r2, r3)
                    opn, w1, w2, wo, r1, r2, r3 = a
                    mi1 = WIDTH_MASK.get(w1.upper(), WORD_MASK)
                    mi2 = WIDTH_MASK.get(w2.upper(), WORD_MASK)
                    mo = WIDTH_MASK.get(wo.upper(), WORD_MASK)
                    va = [v & mi1 for v in self.read_region(r1)]
                    vb = [v & mi2 for v in self.read_region(r2)]
                    vc = [self.do_op(opn, va[i], vb[i]) & mo for i in range(r3.length)]
                    self.write_region(r3, vc)
            elif k == "PARALLEL_OP":
                opn, w1, w2, wo, count, r1, r2, r3 = a
                width = WIDTH_BITS.get(wo.upper(), WORD_BITS)
                mask = (1 << width) - 1
                if min(r1.length, r2.length, r3.length) < count:
                    raise RuntimeError(f"PARALLEL_OP: len < count ({count})")
                va = self.read_region(r1)
                vb = self.read_region(r2)
                vc = [self.do_op(opn, va[i], vb[i]) & mask for i in range(count)]
                self.write_region(r3, vc)
            elif k == "REDUCE_OP":
                opn, win, wacc, count, init, src, dst = a
                width_acc = WIDTH_BITS.get(wacc.upper(), WORD_BITS)
                mask_acc = (1 << width_acc) - 1
                width_in = WIDTH_BITS.get(win.upper(), WORD_BITS)
                mask_in = (1 << width_in) - 1
                if src.length < count or dst.length < 1:
                    raise RuntimeError(f"REDUCE_OP: src.len < count ({count}) or dst.len < 1")
                elems = [v & mask_in for v in self.read_region(src)[:count]]
                opn_u = opn.upper()
                opu = {"SUM": "ADD", "PROD": "MUL",
                       "FSUM": "FADD", "FPROD": "FMUL",
                       "FMIN": "FMIN", "FMAX": "FMAX"}.get(opn_u, opn_u)
                if init is not None:
                    acc = init & mask_acc
                elif opn_u in FLOAT_IDENTITY:
                    acc = FLOAT_IDENTITY[opn_u]
                elif opn_u in ("MIN", "AND"):
                    acc = mask_acc
                elif opn_u == "PROD":
                    acc = 1
                else:  # SUM / MAX / OR / XOR
                    acc = 0
                for e in elems:
                    acc = self.do_op(opu, acc, e) & mask_acc
                self.write_region(dst, [acc & mask_acc])
            elif k == "JMP":
                pc = self.resolve_label(csu, a[0])
                jumped = True
            elif k in ("BEZ", "BNEZ"):
                reg, lbl = a
                v = self.read_region(reg)[0]
                cond = (v == 0) if k == "BEZ" else (v != 0)
                if cond:
                    pc = self.resolve_label(csu, lbl)
                    jumped = True
            elif k == "FAA":
                rd, rs = a
                v = (self.read_region(rd)[0] + self.read_region(rs)[0]) & WORD_MASK
                self.write_region(rd, [v])
            elif k == "CAS":
                ra, rb, rc = a
                va = self.read_region(ra)[0]
                vb = self.read_region(rb)[0]
                vc = self.read_region(rc)[0]
                if va == vb:
                    self.write_region(ra, [vc])
            elif k == "BARRIER":
                self.barriers += 1
            elif k == "NEXT":
                next_csu = a[0]
            elif k == "HALT":
                self.halted = True
                return None
            else:
                raise RuntimeError(f"bad stmt {k}")

            if not jumped:
                pc += 1

        if next_csu is not None:
            return next_csu
        idx = self.order.index(name)
        return self.order[idx + 1] if idx + 1 < len(self.order) else None

    def resolve_label(self, csu: CSU, lbl: str) -> int:
        if lbl not in csu.labels:
            raise RuntimeError(f"undefined label {lbl} in csu {csu.name}")
        return csu.labels[lbl]


# ---------------------------------------------------------------------------
# 5. 写独占检查（CREW）与 Loader / CLI
# ---------------------------------------------------------------------------
def write_region_of(s: Stmt) -> Optional[Tuple[int, int, str]]:
    """返回语句写入 SM 的区间 (start, end, 描述)；原子/控制流豁免返回 None。"""
    k = s.kind
    if k == "SET_SM":
        addr, _ = s.args
        return (addr, addr + 1, f"set SM[{addr}]")
    if k == "CP":
        _src, dst = s.args
        return (dst.start, dst.start + dst.length,
                f"cp -> SM[start={dst.start},len={dst.length}]")
    if k == "OP":
        if len(s.args) == 7:
            _op, _w1, _w2, _wo, _r1, _r2, r3 = s.args
        else:
            _op, _win, _wo, _src, r3 = s.args
        return (r3.start, r3.start + r3.length,
                f"OP -> SM[start={r3.start},len={r3.length}]")
    if k == "PARALLEL_OP":
        _opn, _w1, _w2, _wo, _count, _r1, _r2, r3 = s.args
        return (r3.start, r3.start + r3.length,
                f"PARALLEL.OP -> SM[start={r3.start},len={r3.length}]")
    if k == "REDUCE_OP":
        _opn, _win, _wacc, _count, _init, _src, dst = s.args
        return (dst.start, dst.start + dst.length,
                f"REDUCE.OP -> SM[start={dst.start},len={dst.length}]")
    # FAA / CAS / BARRIER / 控制流：不检查
    return None


def check_write_exclusive(prog: Program) -> List[str]:
    """写独占检查：每个子块内写 SM 区间重叠即报冲突（FAA/CAS 已豁免）。"""
    errors: List[str] = []
    for csu in prog.csus:
        for stmts in csu.sub_units():
            writes: List[Tuple[int, int, str]] = []
            for s in stmts:
                # 一元运算禁止 in-place：输入与输出空间不得重叠
                if s.kind == "OP" and len(s.args) == 5:
                    _op, _win, _wo, src, dst = s.args
                    if (src.start < dst.start + dst.length
                            and dst.start < src.start + src.length):
                        errors.append(
                            f"csu '{csu.name}': 一元运算禁止 in-place —— "
                            f"输入 SM[start={src.start},len={src.length}] 与 "
                            f"输出 SM[start={dst.start},len={dst.length}] 重叠"
                        )
                w = write_region_of(s)
                if w is None:
                    continue
                start, end, desc = w
                for ws, we, wdesc in writes:
                    if start < we and ws < end:
                        errors.append(
                            f"csu '{csu.name}': 同时写冲突 —— {desc} 与 {wdesc} 区间重叠"
                        )
                writes.append(w)
    return errors


# ---- @order_auto 检查：块内指令次序自动推导的前提校验 ----
def desc_region(r: Region) -> str:
    return f"SM[start={r.start},len={r.length}]"


def regions_overlap(a: Region, b: Region) -> bool:
    """两个 SM 区域是否区间相交。"""
    return a.start < b.start + b.length and b.start < a.start + a.length


def stmt_reads_writes(s: Stmt) -> Tuple[List[Region], List[Region]]:
    """提取语句读 / 写的全部 SM 区域。"""
    reads: List[Region] = []
    writes: List[Region] = []
    k = s.kind
    if k == "SET_SM":
        addr, _val = s.args
        writes.append(Region(addr, 1))
    elif k == "CP":
        src, dst = s.args
        reads.append(src)
        writes.append(dst)
    elif k == "OP":
        if len(s.args) == 7:
            _op, _w1, _w2, _wo, r1, r2, r3 = s.args
            reads.extend([r1, r2])
            writes.append(r3)
        else:  # 一元：win, wo, src, dst
            _op, _win, _wo, src, dst = s.args
            reads.append(src)
            writes.append(dst)
    elif k == "PARALLEL_OP":
        _opn, _w1, _w2, _wo, _count, r1, r2, r3 = s.args
        reads.extend([r1, r2])
        writes.append(r3)
    elif k == "REDUCE_OP":
        _opn, _win, _wacc, _count, _init, src, dst = s.args
        reads.append(src)
        writes.append(dst)
    return reads, writes


def is_order_auto(annots: List[Annotation]) -> bool:
    """判断标注列表是否声明了 @order_auto(true)。"""
    for a in annots:
        if a.name != "order_auto":
            continue
        if not a.args:
            return True
        v = a.args[0]
        if v is True or v == "true" or v == 1:
            return True
        if v is False or v == "false" or v == 0:
            return False
    return False


def check_order_auto(prog: Program) -> List[str]:
    """@order_auto 块检查：无控制流/同步/原子；
    访问依赖仅允许 RAW（依次写入），禁止 in-place / WAR / WAW（循环写入）。
    每个子块独立检查。"""
    errors: List[str] = []
    for csu in prog.csus:
        if not is_order_auto(csu.annots):
            continue
        for stmts in csu.sub_units():
            errors.extend(_check_order_auto_stmts(csu, stmts))
    return errors


def _check_order_auto_stmts(csu: CSU, stmts: List[Stmt]) -> List[str]:
    errors: List[str] = []
    for s in stmts:
        if s.kind in ("JMP", "BNEZ", "BEZ", "NEXT", "HALT",
                      "BARRIER", "FAA", "CAS"):
            errors.append(
                f"csu '{csu.name}': @order_auto 块内不允许 {s.kind}（破坏次序无关性）"
            )
    rw = [stmt_reads_writes(s) for s in stmts]
    n = len(stmts)
    for i in range(n):
        ri, wi = rw[i]
        kind_i = stmts[i].kind
        # in-place：指令自身读与写重叠（自依赖）
        for r in ri:
            for w in wi:
                if regions_overlap(r, w):
                    errors.append(
                        f"csu '{csu.name}': @order_auto 禁止 in-place —— "
                        f"{kind_i} 同时读写 {desc_region(r)}"
                    )
        for j in range(i + 1, n):
            rj, wj = rw[j]
            kind_j = stmts[j].kind
            # WAW：写写重叠（循环写入）
            for w1 in wi:
                for w2 in wj:
                    if regions_overlap(w1, w2):
                        errors.append(
                            f"csu '{csu.name}': @order_auto 循环写入（写写）—— "
                            f"{kind_i} 写 {desc_region(w1)} 与 {kind_j} 写 {desc_region(w2)} 重叠"
                        )
            # WAR：前读后写重叠（循环写入）
            for r1 in ri:
                for w2 in wj:
                    if regions_overlap(r1, w2):
                        errors.append(
                            f"csu '{csu.name}': @order_auto 循环写入（读后写）—— "
                            f"{kind_i} 读 {desc_region(r1)} 与 {kind_j} 写 {desc_region(w2)} 重叠"
                        )
    return errors


def stmt_has_self(s: Stmt) -> bool:
    """判断语句是否含 self（地址偏移 +self）。"""
    for a in s.args:
        if isinstance(a, Region) and a.self_off:
            return True
    return False


def concretize_region(r: Region, k: int) -> Region:
    """把 region 里的 self 具体化为核号 k。"""
    start = r.start + (k if r.self_off else 0)
    return Region(start, r.length)


def concretize_stmt(s: Stmt, k: int) -> Stmt:
    """把语句里的 self 地址偏移具体化为核号 k。"""
    args = list(s.args)
    for i, a in enumerate(args):
        if isinstance(a, Region):
            args[i] = concretize_region(a, k)
    return Stmt(s.kind, tuple(args), list(s.annots))


def substitute_stmt(s: Stmt, mapping: Dict[str, int]) -> Stmt:
    """把语句里引用的块参数替换成实参值。"""
    args = list(s.args)
    for i, a in enumerate(args):
        if isinstance(a, Region) and isinstance(a.start, str):
            if a.start not in mapping:
                raise ValueError(f"未定义的块参数 {a.start!r}")
            args[i] = Region(mapping[a.start], a.length, a.self_off)
    return Stmt(s.kind, tuple(args), list(s.annots))


def expand_stmt(s: Stmt, blocks: Dict[str, Block], cursor: List[int]) -> List[Stmt]:
    """展开宏调用（递归处理嵌套调用）；cursor 是私有区地址分配游标。"""
    if s.kind == "BLOCK_CALL":
        name, args = s.args
        if name not in blocks:
            raise ValueError(f"未定义的宏 {name!r}")
        block = blocks[name]
        if len(args) != len(block.params):
            raise ValueError(f"宏 {name} 需要 {len(block.params)} 个参数，给了 {len(args)} 个")
        mapping = dict(zip(block.params, args))
        for pname, psize in block.privates.items():
            mapping[pname] = cursor[0]
            cursor[0] += psize
        result: List[Stmt] = []
        for bs in block.stmts:
            result.extend(expand_stmt(substitute_stmt(bs, mapping), blocks, cursor))
        return result
    return [s]


def expand_blocks(prog: Program) -> None:
    """把各 csu 里的宏调用内联展开。"""
    cursor = [PRIVATE_BASE]
    for csu in prog.csus:
        csu.stmts = [x for s in csu.stmts for x in expand_stmt(s, prog.blocks, cursor)]
        csu.copy_stmts = [x for s in csu.copy_stmts for x in expand_stmt(s, prog.blocks, cursor)]
        csu.io_stmts = [x for s in csu.io_stmts for x in expand_stmt(s, prog.blocks, cursor)]


def block_reads_writes(s: Stmt) -> Tuple[List[Region], List[Region]]:
    """返回语句读 / 写的 SM region 列表。"""
    reads: List[Region] = []
    writes: List[Region] = []
    k = s.kind
    if k == "CP":
        src, dst = s.args
        reads.append(src)
        writes.append(dst)
    elif k == "OP":
        if len(s.args) == 7:
            _op, _w1, _w2, _wo, r1, r2, r3 = s.args
            reads.extend([r1, r2])
            writes.append(r3)
        else:  # 一元：win, wo, src, dst
            _op, _win, _wo, src, dst = s.args
            reads.append(src)
            writes.append(dst)
    elif k == "PARALLEL_OP":
        _opn, _w1, _w2, _wo, _count, r1, r2, r3 = s.args
        reads.extend([r1, r2])
        writes.append(r3)
    elif k == "REDUCE_OP":
        _opn, _win, _wacc, _count, _init, src, dst = s.args
        reads.append(src)
        writes.append(dst)
    elif k == "SET_SM":
        addr, _val = s.args
        writes.append(Region(addr, 1))
    return reads, writes


def check_block_purity(block: Block) -> List[str]:
    """检查宏是否符合纯函数规则（in/out 方向 + 禁止硬编码 SM 地址 + 私有区豁免）。"""
    errors: List[str] = []
    out_params = set(block.outs)
    in_params = set(block.params) - out_params
    private_names = set(block.privates.keys())
    for s in block.stmts:
        reads, writes = block_reads_writes(s)
        # 规则 3：禁止硬编码全局 SM 地址
        for r in reads + writes:
            if isinstance(r.start, int):
                errors.append(
                    f"宏 '{block.name}': 硬编码 SM 地址 SM[{r.start}]，应通过参数"
                )
        # 规则 1：写 SM 的参数必须是 out，读 SM 的参数必须是 in
        for r in writes:
            if isinstance(r.start, str) and r.start not in private_names and r.start not in out_params:
                errors.append(
                    f"宏 '{block.name}': 写参数 '{r.start}'，但它不是 out 参数"
                )
        for r in reads:
            if isinstance(r.start, str) and r.start not in private_names and r.start not in in_params:
                errors.append(
                    f"宏 '{block.name}': 读参数 '{r.start}'，但它不是 in 参数"
                )
    return errors


def check_blocks(prog: Program) -> None:
    """检查所有块的纯函数性。"""
    errors: List[str] = []
    for block in prog.blocks.values():
        errors.extend(check_block_purity(block))
    if errors:
        raise ValueError("块纯度检查失败:\n  " + "\n  ".join(errors))


def check_resolved(prog: Program) -> None:
    """检查展开后无残留的参数引用。"""
    for csu in prog.csus:
        for stmts in csu.sub_units():
            for s in stmts:
                for a in s.args:
                    if isinstance(a, Region) and isinstance(a.start, str):
                        raise ValueError(f"未定义的地址参数 {a.start!r}")


def _expand_self_list(stmts: List[Stmt], n: Optional[int]) -> List[Stmt]:
    new_stmts: List[Stmt] = []
    for s in stmts:
        if stmt_has_self(s):
            if n is None:
                raise ValueError("使用了 self 但未声明 @@cores(N)")
            for k in range(n):
                new_stmts.append(concretize_stmt(s, k))
        else:
            new_stmts.append(s)
    return new_stmts


def expand_self(prog: Program) -> None:
    """把含 self 的指令展开为每条核一份（就地展开到各 csu）。"""
    n = prog.num_cores
    for csu in prog.csus:
        csu.stmts = _expand_self_list(csu.stmts, n)
        csu.copy_stmts = _expand_self_list(csu.copy_stmts, n)
        csu.io_stmts = _expand_self_list(csu.io_stmts, n)


# ---------------------------------------------------------------------------
# 8. issue06 分析工具（空间 / 计算 / 交换复杂度、紧致性、最短 CSU 周期）
# ---------------------------------------------------------------------------
def analyze_complexity(prog: Program) -> Dict[str, int]:
    """静态分析：空间 / 计算 / 交换复杂度。

    空间复杂度 = 程序使用的 SM 地址空间上界（max 绝对地址 + 长度）；
    计算复杂度 = 计算指令数（OP / PARALLEL.OP / REDUCE.OP）；
    交换复杂度 = 拷贝指令数（cp）；
    返回 dict：{"space": int, "compute": int, "exchange": int}。
    """
    space = 0
    compute = 0
    exchange = 0
    for csu in prog.csus:
        for stmts in csu.sub_units():
            for s in stmts:
                k = s.kind
                if k == "SET_SM":
                    addr, _val = s.args
                    space = max(space, addr + 1)
                elif k == "CP":
                    exchange += 1
                    _src, dst = s.args
                    if isinstance(dst.start, int):
                        space = max(space, dst.start + dst.length)
                    if isinstance(_src.start, int):
                        space = max(space, _src.start + _src.length)
                elif k in ("OP", "PARALLEL_OP", "REDUCE_OP"):
                    compute += 1
                    for a in s.args:
                        if isinstance(a, Region) and isinstance(a.start, int):
                            space = max(space, a.start + a.length)
    return {"space": space, "compute": compute, "exchange": exchange}


def analyze_compactness(prog: Program) -> float:
    """紧致性 = 实际占用的 SM 字数 / 地址跨度（0~1，越高越紧凑）。"""
    used: set = set()
    max_addr = 0
    for csu in prog.csus:
        for stmts in csu.sub_units():
            for s in stmts:
                for a in s.args:
                    if isinstance(a, Region) and isinstance(a.start, int):
                        for x in range(a.start, a.start + a.length):
                            used.add(x)
                            max_addr = max(max_addr, x + 1)
                if s.kind == "SET_SM":
                    addr, _val = s.args
                    used.add(addr)
                    max_addr = max(max_addr, addr + 1)
    if max_addr == 0:
        return 0.0
    return len(used) / max_addr


def min_csu_period(prog: Program) -> int:
    """可支持的最短 CSU 周期（时隙数）= 所有 CSU 的 task_period 最小值。"""
    periods = [c.task_period() for c in prog.csus]
    return min(periods) if periods else 1

def load(src: str) -> Machine:
    toks = lex(src)
    prog = Parser(toks).parse_program()
    if not prog.csus:
        raise ValueError("empty program")
    check_blocks(prog)
    expand_blocks(prog)
    check_resolved(prog)
    expand_self(prog)
    errors = check_order_auto(prog)
    if errors:
        raise RuntimeError("@order_auto 检查失败（块内存在循环写入或不确定性）:\n  " + "\n  ".join(errors))
    errors = check_write_exclusive(prog)
    if errors:
        raise RuntimeError("写独占检查失败（同一 csu 内 SM 同时写冲突）:\n  " + "\n  ".join(errors))
    return Machine(prog)


def main(argv: List[str]) -> int:
    if len(argv) < 2:
        print("usage: python pasm.py <file.pasm> [entry_csu]")
        return 1
    with open(argv[1], "r", encoding="utf-8") as f:
        src = f.read()
    m = load(src)
    entry = argv[2] if len(argv) > 2 else None
    m.run(entry)
    print("halted. barriers =", m.barriers)
    for a in m.prog.file_annots:
        print(f"@@{a.name}({', '.join(map(str, a.args))})")
    for csu in m.prog.csus:
        if csu.task_tick_count:
            print(f"@task_tick_count({csu.task_tick_count}) -> csu '{csu.name}'")
    print("SM[0..15] =", [m.rd_sm(i) for i in range(16)])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))