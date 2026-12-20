#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""PASM 链接器（原型）：把多个 PASM 文件合并为一个新源文件。

链接配置使用独立文件（类似 Makefile），不写死在 PASM 源码里：

    # PASMfile
    main = main.pasm
    output = merged.pasm

    [module lib1.pasm]
    time_offset = 1500        ; 该模块整体时间偏移（整数时隙数）
    addr_offset = 0x10000     ; 该模块所有 SM 地址整体偏移（重定位）

用法：python linker.py <PASMfile>
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pasm
from pasm import Program, CSU, Stmt, Region, Block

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


def scan_macro_names(src: str) -> set:
    """轻量扫描源文件里的 @macro 名字（用于链接时先收集全部宏名）。"""
    return set(re.findall(r'@macro\s+([A-Za-z_]\w*)', src))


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
    if k == "BLOCK_CALL":
        name, args = s.args
        return f"@{name}({', '.join(str(a) for a in args)})"
    raise ValueError(f"unparse：未知语句 {k}")


def unparse_program(prog: Program) -> str:
    lines = []
    for a in prog.file_annots:
        args = ", ".join(str(x) for x in a.args)
        lines.append(f"@@{a.name}({args})")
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
    for csu in prog.csus:
        if csu.task_tick_count:
            lines.append(f"@task_tick_count({csu.task_tick_count})")
        lines.append(f"csu {csu.name} {{")
        # in/out 声明：服务契约的输入/输出存储块接口（先于语句输出）
        if csu.inputs:
            lines.append("    in { " + " ".join(fmt_region(r) for r in csu.inputs) + " }")
        if csu.outputs:
            lines.append("    out { " + " ".join(fmt_region(r) for r in csu.outputs) + " }")
        for s in csu.stmts:
            lines.append("    " + unparse_stmt(s))
        if csu.copy_stmts:
            lines.append("    copy {")
            for s in csu.copy_stmts:
                lines.append("        " + unparse_stmt(s))
            lines.append("    }")
        if csu.io_stmts:
            lines.append("    io {")
            for s in csu.io_stmts:
                lines.append("        " + unparse_stmt(s))
            lines.append("    }")
        if csu.start_at_offset:
            lines.append(f"}} @start_at_offset({csu.start_at_offset})")
        else:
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
    for csu in prog.csus:
        for attr in ("stmts", "copy_stmts", "io_stmts"):
            lst = getattr(csu, attr)
            for i, s in enumerate(lst):
                lst[i] = relocate_stmt(s, off)
        # in/out 声明的存储块地址同样重定位（符号名不重定位，与语句一致）
        csu.inputs = [relocate_region(r, off) for r in csu.inputs]
        csu.outputs = [relocate_region(r, off) for r in csu.outputs]
    for block in prog.blocks.values():
        for i, s in enumerate(block.stmts):
            block.stmts[i] = relocate_stmt(s, off)


# ---------------------------------------------------------------------------
# 4. 合并
# ---------------------------------------------------------------------------
def link(cfg: LinkConfig, base_dir: str = ".") -> Program:
    main_path = os.path.join(base_dir, cfg.main)
    main_src = open(main_path, encoding="utf-8").read()
    # 第一遍：收集所有文件的宏名（含冲突检测）
    all_names = scan_macro_names(main_src)
    for mfile, _toff, _aoff in cfg.modules:
        m_src = open(os.path.join(base_dir, mfile), encoding="utf-8").read()
        for n in scan_macro_names(m_src):
            if n in all_names:
                raise ValueError(f"链接冲突：宏 '{n}' 重复定义")
            all_names.add(n)
    # 第二遍：parse 主文件，注入全部宏名占位，使跨文件宏调用能被识别
    parser = pasm.Parser(pasm.lex(main_src))
    parser.blocks = {n: Block(n, [], [], []) for n in all_names}
    main_prog = parser.parse_program()
    main_csu_names = {b.name for b in main_prog.csus}
    for mfile, toff, aoff in cfg.modules:
        mpath = os.path.join(base_dir, mfile)
        mprog = pasm.Parser(pasm.lex(open(mpath, encoding="utf-8").read())).parse_program()
        # 地址重算：模块所有绝对地址加 addr_offset
        if aoff:
            relocate_program(mprog, aoff)
        # 宏定义合并（覆盖占位）
        for name, blk in mprog.blocks.items():
            main_prog.blocks[name] = blk
        # csu 名冲突检测
        for b in mprog.csus:
            if b.name in main_csu_names:
                raise ValueError(f"链接冲突：csu '{b.name}' 在主文件与模块 '{mfile}' 中重名")
            main_csu_names.add(b.name)
        # csu 拼接：time_offset（时隙数）设为模块第一个 csu 的起始时间偏移
        if mprog.csus:
            if toff:
                mprog.csus[0].start_at_offset = toff
            for b in mprog.csus:
                main_prog.csus.append(b)
    main_prog.order = [b.name for b in main_prog.csus]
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
    print(f"linked -> {cfg.output}  ({len(prog.csus)} csus, {len(prog.blocks)} blocks)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))