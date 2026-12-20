# -*- coding: utf-8 -*-
"""
PASM dialect：op 定义、构造辅助、读写区域提取。

对应原始 PASM 的语句种类，映射到 MLIR 风格的 Operation：

  PASM 语句          →  pasm dialect op
  set SM[a] v        →  pasm.set {target, value}
  cp src dst         →  pasm.cp {src, dst}
  OP[op] a b c       →  pasm.op {opcode, w1, w2, wo, a, b, c}   (二元)
  OP[op] src dst     →  pasm.op {opcode, win, wo, src, dst}     (一元)
  PARALLEL.OP        →  pasm.parallel {opname, w1, w2, wo, count, a, b, c}
  REDUCE.OP          →  pasm.reduce {opname, win, wacc, count, init, src, dst}
  JMP / BEZ / BNEZ   →  pasm.jmp / pasm.bez / pasm.bnez {label, ...}
  FAA / CAS          →  pasm.faa / pasm.cas
  BARRIER            →  pasm.barrier
  NEXT / HALT        →  pasm.next / pasm.halt
  csu {...}         →  pasm.csu {name, order_auto, task_tick_count, start_at_offset,
                                  inputs, outputs}（三个 region：compute/copy/io）
  @macro name(...)   →  pasm.macro {name, params, outs, privates} (function-like region)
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
    # pasm.faa / pasm.cas / 控制流 / 同步不在此建模读写（与 impl/pasm.py 的
    # stmt_reads_writes 一致）：原子/同步在 @order_auto 中单独拒绝，写独占已豁免。
    return reads, writes


# 写独占检查豁免的 op：原子原语 / 同步 / 控制流 / 宏调用不参与「同时写」判定
WRITE_EXEMPT_OPS = {
    "pasm.faa", "pasm.cas", "pasm.barrier",
    "pasm.jmp", "pasm.bez", "pasm.bnez", "pasm.next", "pasm.halt",
    "pasm.call",
}


def write_sm_region(op: Operation) -> Optional[RegionAttr]:
    """返回 op 写入 SM 的区域（写独占检查用）；原子/同步/控制流豁免返回 None。"""
    if op.name in WRITE_EXEMPT_OPS:
        return None
    _, writes = op_reads_writes(op)
    return writes[0] if writes else None


def regions_overlap(a: RegionAttr, b: RegionAttr) -> bool:
    """两个 SM 区域是否区间相交。start 须为具体 int。"""
    if isinstance(a.start, int) and isinstance(b.start, int):
        return a.start < b.start + b.length and b.start < a.start + a.length
    # 含块参数（str start）无法静态判重，视为不重叠（由块纯度检查兜底）
    return False


def csu_units(csu: Operation) -> List[List[Operation]]:
    """返回 csu 的三个子块（compute / copy / io）的 op 列表。"""
    units = [list(region.body.operations) for region in csu.regions]
    while len(units) < 3:
        units.append([])
    return units[:3]


def macro_ops(macro: Operation) -> List[Operation]:
    """返回 pasm.macro 体（单块 region）内的 op 列表。"""
    if not macro.regions:
        return []
    return list(macro.regions[0].body.operations)