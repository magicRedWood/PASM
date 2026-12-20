# -*- coding: utf-8 -*-
"""
PASM dialect 检查器（verifier）。

移植原始 pasm.py 的三个检查器到 Operation 层：
  - 写独占检查（CREW）：每个子块（compute/copy/io）内写 SM 区间重叠 → 报错
  - @order_auto 检查：仅允许 RAW（依次写入），禁止 WAR / WAW / in-place
  - @macro 纯度检查：in/out 方向 + 禁止硬编码 SM 地址 + 私有区（@private）豁免

关键点：这三个检查器的逻辑与 pasm.py 几乎逐行对应，只是操作对象从
`Stmt(kind, args)` 换成 `Operation(name, attrs)` —— 这正是「PASM 语义在
dialect 风格下可无损保留」的直接证据。
"""

from typing import List, Tuple

from ir import Operation, RegionAttr
from pasm_dialect import (
    csu_units, macro_ops, op_reads_writes, regions_overlap, write_sm_region,
)


# 破坏次序无关性的 op（控制流 / 同步 / 原子）
CONTROL_OPS = {"pasm.jmp", "pasm.bnez", "pasm.bez", "pasm.next", "pasm.halt"}
SYNC_OPS = {"pasm.barrier", "pasm.faa", "pasm.cas"}


# ---------------------------------------------------------------------------
# 结构遍历辅助
# ---------------------------------------------------------------------------
def module_ops(module_op: Operation) -> List[Operation]:
    """返回 module region 内的顶层 op（csus / macros）。"""
    if not module_op.regions:
        return []
    return list(module_op.regions[0].body.operations)


def find_csus(module_op: Operation) -> List[Operation]:
    return [op for op in module_ops(module_op) if op.name == "pasm.csu"]


def find_macros(module_op: Operation) -> List[Operation]:
    return [op for op in module_ops(module_op) if op.name == "pasm.macro"]


# ---------------------------------------------------------------------------
# 1. 写独占检查（CREW）
# ---------------------------------------------------------------------------
def verify_write_exclusive(module_op: Operation) -> List[str]:
    """每个子块（compute/copy/io）内写 SM 区间重叠即报错（FAA/CAS 已豁免）。"""
    errors: List[str] = []
    for csu in find_csus(module_op):
        name = csu.attr_value("name", "?")
        for unit in csu_units(csu):
            writes: List[RegionAttr] = []
            for op in unit:
                w = write_sm_region(op)
                if w is None:
                    continue
                for prev in writes:
                    if regions_overlap(w, prev):
                        errors.append(
                            f"csu '{name}': 同时写冲突 —— {w} 与 {prev} 区间重叠"
                        )
                writes.append(w)
    return errors


# ---------------------------------------------------------------------------
# 2. @order_auto 检查
# ---------------------------------------------------------------------------
def verify_order_auto(module_op: Operation) -> List[str]:
    """order_auto 块：无控制流/同步/原子，且仅允许 RAW 依赖。每个子块独立检查。"""
    errors: List[str] = []
    for csu in find_csus(module_op):
        if not csu.attr_value("order_auto", False):
            continue
        name = csu.attr_value("name", "?")
        for unit in csu_units(csu):
            ops = unit
            for op in ops:
                if op.name in CONTROL_OPS | SYNC_OPS:
                    errors.append(
                        f"csu '{name}': @order_auto 块内不允许 {op.name}（破坏次序无关性）"
                    )
            rw = [op_reads_writes(op) for op in ops]
            n = len(ops)
            for i in range(n):
                ri, wi = rw[i]
                kind_i = ops[i].name
                # in-place：自身读与写重叠（自依赖）
                for r in ri:
                    for w in wi:
                        if regions_overlap(r, w):
                            errors.append(
                                f"csu '{name}': @order_auto 禁止 in-place —— {kind_i} 同时读写 {r}"
                            )
                for j in range(i + 1, n):
                    rj, wj = rw[j]
                    kind_j = ops[j].name
                    # WAW：写写重叠（循环写入）
                    for w1 in wi:
                        for w2 in wj:
                            if regions_overlap(w1, w2):
                                errors.append(
                                    f"csu '{name}': @order_auto 循环写入（写写）—— "
                                    f"{kind_i} 写 {w1} 与 {kind_j} 写 {w2} 重叠"
                                )
                    # WAR：前读后写重叠（循环写入）
                    for r1 in ri:
                        for w2 in wj:
                            if regions_overlap(r1, w2):
                                errors.append(
                                    f"csu '{name}': @order_auto 循环写入（读后写）—— "
                                    f"{kind_i} 读 {r1} 与 {kind_j} 写 {w2} 重叠"
                                )
    return errors


# ---------------------------------------------------------------------------
# 3. @macro 纯度检查
# ---------------------------------------------------------------------------
def verify_macro_purity(module_op: Operation) -> List[str]:
    """检查 pasm.macro 是否符合纯函数规则（in/out 方向 + 禁止硬编码 SM + 私有区豁免）。"""
    errors: List[str] = []
    for macro in find_macros(module_op):
        name = macro.attr_value("name", "?")
        params = macro.get_attr("params")   # ArrayAttr of StrAttr
        outs = macro.get_attr("outs")       # ArrayAttr of StrAttr
        privates = macro.get_attr("privates") or {}   # dict: 私有区名 -> size
        param_names = [e.value for e in params.elements] if params else []
        out_names = [e.value for e in outs.elements] if outs else []
        in_names = [p for p in param_names if p not in out_names]
        private_names = set(privates.keys())
        for op in macro_ops(macro):
            reads, writes = op_reads_writes(op)
            # 规则 3：禁止硬编码全局 SM 地址
            for r in reads + writes:
                if isinstance(r.start, int):
                    errors.append(
                        f"宏 '{name}': 硬编码 SM 地址 SM[{r.start}]，应通过参数"
                    )
            # 规则 1：写 SM 的参数必须是 out，读 SM 的参数必须是 in（私有区豁免）
            for r in writes:
                if (isinstance(r.start, str) and r.start not in private_names
                        and r.start not in out_names):
                    errors.append(
                        f"宏 '{name}': 写参数 '{r.start}'，但它不是 out 参数"
                    )
            for r in reads:
                if (isinstance(r.start, str) and r.start not in private_names
                        and r.start not in in_names):
                    errors.append(
                        f"宏 '{name}': 读参数 '{r.start}'，但它不是 in 参数"
                    )
    return errors


# ---------------------------------------------------------------------------
# 总验证
# ---------------------------------------------------------------------------
def verify(module_op: Operation) -> List[str]:
    """运行全部检查（静态 IR 验证，不展开宏调用 / self），返回错误列表。"""
    errors: List[str] = []
    errors.extend(verify_macro_purity(module_op))
    errors.extend(verify_write_exclusive(module_op))
    errors.extend(verify_order_auto(module_op))
    return errors
