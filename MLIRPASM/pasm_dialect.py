# -*- coding: utf-8 -*-
"""
PASM dialect：op 定义、构造辅助、读写区域提取。

对应原始 PASM 的语句种类，映射到 MLIR 风格的 Operation：

  PASM 语句          →  pasm dialect op
  set SM[a] v        →  pasm.set {target, value}
  cp src dst         →  pasm.cp {src, dst}
  CPU[k].OP[...]     →  pasm.op {cpu, opcode, a, b, c}     (二元)
                      →  pasm.op {cpu, opcode, src, dst}   (一元)
  PARALLEL.OP        →  pasm.parallel {cpu, opname, w1, w2, wo, count, a, b, c}
  REDUCE.OP          →  pasm.reduce {cpu, opname, win, wacc, count, init, src, dst}
  JMP / BEZ / BNEZ   →  pasm.jmp / pasm.bez / pasm.bnez {label, ...}
  FAA / CAS          →  pasm.faa / pasm.cas
  BARRIER            →  pasm.barrier
  NEXT / HALT        →  pasm.next / pasm.halt
  beat {...}         →  pasm.beat {name, order_auto} (region)
  @block name(...)   →  pasm.block {name, params, outs} (function-like region)
  @name(args)        →  pasm.call {name, args}
"""

from typing import Any, List, Optional, Tuple

from ir import (
    Attr, ArrayAttr, BoolAttr, FloatAttr, IntAttr, Operation,
    RegionAttr, StrAttr,
)


PASM = "pasm"


def op(op_name: str, **attrs: Any) -> Operation:
    """构造 pasm op，attrs 值自动包装为对应的 Attr。"""
    wrapped = {}
    for k, v in attrs.items():
        if isinstance(v, Attr):
            wrapped[k] = v
        elif isinstance(v, bool):
            wrapped[k] = BoolAttr(v)
        elif isinstance(v, int):
            wrapped[k] = IntAttr(v)
        elif isinstance(v, float):
            wrapped[k] = FloatAttr(v)
        elif isinstance(v, str):
            wrapped[k] = StrAttr(v)
        else:
            wrapped[k] = v  # RegionAttr 等已包装
    return Operation(f"{PASM}.{op_name}", attrs=wrapped)


# ---------------------------------------------------------------------------
# 读写区域提取
# ---------------------------------------------------------------------------
def op_reads_writes(op: Operation) -> Tuple[List[RegionAttr], List[RegionAttr]]:
    """提取 op 读 / 写的全部 SM 区域，返回 (reads, writes)。"""
    reads: List[RegionAttr] = []
    writes: List[RegionAttr] = []
    name = op.name
    if name == "pasm.set":
        writes.append(op.attrs["target"])
    elif name == "pasm.cp":
        reads.append(op.attrs["src"])
        writes.append(op.attrs["dst"])
    elif name == "pasm.op":
        if "c" in op.attrs:  # 二元：a op b -> c
            reads.extend([op.attrs["a"], op.attrs["b"]])
            writes.append(op.attrs["c"])
        else:                # 一元：op src -> dst
            reads.append(op.attrs["src"])
            writes.append(op.attrs["dst"])
    elif name == "pasm.parallel":
        reads.extend([op.attrs["a"], op.attrs["b"]])
        writes.append(op.attrs["c"])
    elif name == "pasm.reduce":
        reads.append(op.attrs["src"])
        writes.append(op.attrs["dst"])
    elif name in ("pasm.faa", "pasm.cas"):
        # 原子原语：读写同一区域（简化建模为读+写）
        reads.append(op.attrs["r1"])
        writes.append(op.attrs["r1"])
    return reads, writes


def write_sm_region(op: Operation) -> Optional[RegionAttr]:
    """返回 op 写入 SM 的区域（写独占检查用）；原子豁免返回 None。"""
    _, writes = op_reads_writes(op)
    for w in writes:
        return w
    return None


def regions_overlap(a: RegionAttr, b: RegionAttr) -> bool:
    """两个 SM 区域是否区间相交。start 须为具体 int。"""
    if isinstance(a.start, int) and isinstance(b.start, int):
        return a.start < b.start + b.length and b.start < a.start + a.length
    # 含块参数（str start）无法静态判重，视为不重叠（由块纯度检查兜底）
    return False