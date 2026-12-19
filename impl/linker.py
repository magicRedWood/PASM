#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""PASM 链接器（原型）：把多个 PASM 文件合并为一个新源文件。

链接配置使用独立文件（类似 Makefile），不写死在 PASM 源码里：

    # PASMfile
    main = main.pasm
    output = merged.pasm

    [module lib1.pasm]
    time_offset = 1500        ; 该模块 beat 相位偏移（整数节拍数）
    addr_offset = 0x10000     ; 该模块所有 SM 地址整体偏移（重定位）

用法：python linker.py <PASMfile>
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pasm
from pasm import Program, Beat, Stmt, Region, Block

# ---------------------------------------------------------------------------
# 1. 链接配置解析
# ---------------------------------------------------------------------------
class LinkConfig:
    def __init__(self):
        self.main = None
        self.output = "merged.pasm"
        self.modules = []  # [(file, time_offset, addr_offset)]


def parse_linkfile(path: str) -> LinkConfig:
    cfg = LinkConfig()
    cur = None
    with open(path, "r", encoding="utf-8") as f:
        for raw in f:
            line = raw.split(";")[0].strip()  # 去掉注释
            if not line:
                continue
            if line.startswith("[") and line.endswith("]"):
                inner = line[1:-1].strip()
                if not inner.startswith("module "):
                    raise ValueError(f"未知配置段 {line!r}")
                cur = inner[len("module "):].strip()
                cfg.modules.append([cur, 0, 0])
                continue
            if "=" not in line:
                raise ValueError(f"配置行缺少 '=': {line!r}")
            k, v = [x.strip() for x in line.split("=", 1)]
            if k == "main":
                cfg.main = v
            elif k == "output":
                cfg.output = v
            elif k == "time_offset" and cur is not None:
                cfg.modules[-1][1] = int(v, 0)
            elif k == "addr_offset" and cur is not None:
                cfg.modules[-1][2] = int(v, 0)
            else:
                raise ValueError(f"未知配置键 {k!r}")
    if cfg.main is None:
        raise ValueError("链接配置缺少 main")
    return cfg


def parse_ps(v: str) -> int:
    v = v.strip().lower()
    if v.endswith("ps"):
        v = v[:-2]
    return int(v, 0)


# ---------------------------------------------------------------------------
# 2. unparse：AST -> PASM 文本（反向序列化）
# ---------------------------------------------------------------------------
def fmt_region(r: Region) -> str:
    base = r.start
    s = f"start={base}"
    if r.self_off:
        s += "+self"
    return f"SM[{s},len={r.length}]"


def unparse_stmt(s: Stmt) -> str:
    k = s.kind
    if k == "SET_SM":
        addr, val = s.args
        return f"set SM[{addr}] {val}"
    if k == "CP":
        src, dst = s.args
        return f"cp {fmt_region(src)} {fmt_region(dst)}"
    if k == "OP":
        if len(s.args) == 5:
            opn, win, wo, src, dst = s.args
            return f"OP[{opn}({win}->{wo})] {fmt_region(src)} {fmt_region(dst)}"
        opn, w1, w2, wo, r1, r2, r3 = s.args
        return f"OP[{opn}({w1},{w2}->{wo})] {fmt_region(r1)} {fmt_region(r2)} {fmt_region(r3)}"
    if k == "PARALLEL_OP":
        opn, w1, w2, wo, count, r1, r2, r3 = s.args
        return (f"PARALLEL.OP[{opn}({w1},{w2}->{wo}),count={count}] "
                f"{fmt_region(r1)} {fmt_region(r2)} {fmt_region(r3)}")
    if k == "REDUCE_OP":
        opn, win, wacc, count, init, src, dst = s.args
        init_part = f",init={init}" if init is not None else ""
        return (f"REDUCE.OP[{opn}({win}->{wacc}),count={count}{init_part}] "
                f"{fmt_region(src)} {fmt_region(dst)}")
    if k == "JMP":
        return f"JMP {s.args[0]}"
    if k in ("BEZ", "BNEZ"):
        reg, lbl = s.args
        return f"{k} {fmt_region(reg)} {lbl}"
    if k == "NEXT":
        return f"NEXT {s.args[0]}"
    if k == "HALT":
        return "HALT"
    if k == "FAA":
        rd, rs = s.args
        return f"FAA {fmt_region(rd)} {fmt_region(rs)}"
    if k == "CAS":
        ra, rb, rc = s.args
        return f"CAS {fmt_region(ra)} {fmt_region(rb)} {fmt_region(rc)}"
    if k == "BARRIER":
        return "BARRIER"
    raise ValueError(f"unparse：未知语句 {k}")


def unparse_program(prog: Program) -> str:
    lines = []
    for a in prog.file_annots:
        args = ", ".join(str(x) for x in a.args)
        lines.append(f"@@{a.name}({args})")
    if prog.delta_t:
        lines.append(f"delta_t={prog.delta_t.value}.{prog.delta_t.unit}")
    for name, block in prog.blocks.items():
        param_strs = []
        for p in block.params:
            if p in block.outs:
                param_strs.append(f"out {p}")
            else:
                param_strs.append(p)
        lines.append(f"@macro {name}({', '.join(param_strs)}) {{")
        for pname, psize in block.privates.items():
            lines.append(f"    @private {pname} = {psize}")
        for s in block.stmts:
            lines.append("    " + unparse_stmt(s))
        lines.append("}")
        lines.append("")
    # 子块：compute 直接写，copy/io 用显式子块
    delay_map = dict(prog.delays)
    for beat in prog.beats:
        d = delay_map.get(beat.name, 0)
        if d:
            lines.append(f"delay {d}")
        lines.append(f"beat {beat.name} {{")
        for s in beat.stmts:
            lines.append("    " + unparse_stmt(s))
        if beat.copy_stmts:
            lines.append("    copy {")
            for s in beat.copy_stmts:
                lines.append("        " + unparse_stmt(s))
            lines.append("    }")
        if beat.io_stmts:
            lines.append("    io {")
            for s in beat.io_stmts:
                lines.append("        " + unparse_stmt(s))
            lines.append("    }")
        lines.append("}")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# 3. 地址重算 / 时间偏移
# ---------------------------------------------------------------------------
def relocate_region(r: Region, off: int) -> Region:
    if isinstance(r.start, int):
        return Region(r.start + off, r.length, r.self_off)
    return r  # 符号名（块参数）不重定位，由调用点决定


def relocate_stmt(s: Stmt, off: int) -> Stmt:
    args = list(s.args)
    if s.kind == "SET_SM":
        # set 的地址是裸 int（非 Region），单独重定位
        args[0] = args[0] + off
    else:
        for i, a in enumerate(args):
            if isinstance(a, Region):
                args[i] = relocate_region(a, off)
    return Stmt(s.kind, tuple(args), list(s.annots))


def relocate_program(prog: Program, off: int) -> None:
    """把 prog 里所有 SM 绝对地址加 off（就地）。"""
    for beat in prog.beats:
        for attr in ("stmts", "copy_stmts", "io_stmts"):
            lst = getattr(beat, attr)
            for i, s in enumerate(lst):
                lst[i] = relocate_stmt(s, off)
    for block in prog.blocks.values():
        for i, s in enumerate(block.stmts):
            block.stmts[i] = relocate_stmt(s, off)


# ---------------------------------------------------------------------------
# 4. 合并
# ---------------------------------------------------------------------------
def link(cfg: LinkConfig, base_dir: str = ".") -> Program:
    main_path = os.path.join(base_dir, cfg.main)
    main_prog = pasm.Parser(pasm.lex(open(main_path, encoding="utf-8").read())).parse_program()
    for mfile, toff, aoff in cfg.modules:
        mpath = os.path.join(base_dir, mfile)
        mprog = pasm.Parser(pasm.lex(open(mpath, encoding="utf-8").read())).parse_program()
        # 地址重算：模块所有绝对地址加 addr_offset
        if aoff:
            relocate_program(mprog, aoff)
        # 宏定义合并（同名冲突此处直接覆盖，原型不检查）
        main_prog.blocks.update(mprog.blocks)
        # beat 拼接：模块第一个 beat 前加 time_offset 的 delay
        if mprog.beats:
            if toff:
                main_prog.delays.append((mprog.beats[0].name, toff))
            for b in mprog.beats:
                main_prog.beats.append(b)
    main_prog.order = [b.name for b in main_prog.beats]
    return main_prog


# ---------------------------------------------------------------------------
# 5. CLI
# ---------------------------------------------------------------------------
def main(argv):
    if len(argv) < 2:
        print("usage: python linker.py <PASMfile>")
        return 1
    cfg = parse_linkfile(argv[1])
    base_dir = os.path.dirname(os.path.abspath(argv[1]))
    prog = link(cfg, base_dir)
    with open(os.path.join(base_dir, cfg.output), "w", encoding="utf-8") as f:
        f.write(unparse_program(prog))
    print(f"linked -> {cfg.output}  ({len(prog.beats)} beats, {len(prog.blocks)} blocks)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))