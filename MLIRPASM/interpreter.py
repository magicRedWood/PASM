# -*- coding: utf-8 -*-
"""
参考解释器：执行 pasm.module IR，补齐执行语义（spec 差异 3）。

移植 impl/pasm.py 的 Machine 执行逻辑到 Operation 层：
  - 内存模型：单一共享内存 SM（全局 dict），无 CPU 私有内存
  - csu 顺序执行，csu 内按 compute → copy → io 三个子块顺序执行（JMP/BNEZ/BEZ 跳转）
  - 运算单元 do_op 与 pasm.py 逐行一致（整数 / 浮点 f32 / 位运算，按位宽签名 mask）

执行前做两个 lowering pass（对应原始 pasm.py 的 expand_blocks / expand_self）：
  - inline_calls ：pasm.call 内联展开（宏参数替换为实参，@private 分配独立地址）
  - expand_self ：self 核号参数化展开为每条核一份

运行：python interpreter.py <file.pasm>
"""

import struct
import sys
from typing import Any, Dict, List, Optional

from ir import Operation, RegionAttr
from parser import parse
from checker import module_ops
from pasm_dialect import csu_units, macro_ops


WORD_BITS = 32
WORD_MASK = (1 << WORD_BITS) - 1
WIDTH_BITS = {"BYTE": 8, "WORD": 16, "DWORD": 32, "QWORD": 64, "F32": 32}
WIDTH_MASK = {k: (1 << v) - 1 for k, v in WIDTH_BITS.items()}
PRIVATE_BASE = 0x100000   # 宏私有临时区起始地址（与 impl/pasm.py 一致）
FLOAT_IDENTITY = {"FSUM": 0x00000000, "FPROD": 0x3F800000,
                  "FMIN": 0x7F800000, "FMAX": 0xFF800000}


def _f32(bits: int) -> float:
    return struct.unpack("<f", struct.pack("<I", bits & WORD_MASK))[0]


def _fb(x: float) -> int:
    return struct.unpack("<I", struct.pack("<f", x))[0]


# ---------------------------------------------------------------------------
# lowering pass 1：inline_calls（块调用内联展开）
# ---------------------------------------------------------------------------
def _substitute_region(r: RegionAttr, mapping: Dict[str, Any]) -> RegionAttr:
    """把 RegionAttr 里的块参数名（str start）替换成实参值。"""
    start = r.start
    if isinstance(start, str):
        if start not in mapping:
            raise ValueError(f"未定义的块参数 {start!r}")
        start = mapping[start]
    return RegionAttr(start, r.length, r.self_off)


def _substitute_op(op: Operation, mapping: Dict[str, Any]) -> Operation:
    """把 op 里引用的块参数替换成实参值。"""
    new_attrs = dict(op.attrs)
    for k, v in new_attrs.items():
        if isinstance(v, RegionAttr):
            new_attrs[k] = _substitute_region(v, mapping)
    new_op = Operation(op.name, list(op.operands), list(op.results), new_attrs, list(op.regions))
    return new_op


def inline_calls(module_op: Operation) -> Operation:
    """把各 csu 里的 pasm.call 内联展开（递归处理嵌套调用 + @private 分配）。"""
    macros = {op.attr_value("name"): op for op in module_ops(module_op) if op.name == "pasm.macro"}

    def expand(op: Operation, cursor: List[int]) -> List[Operation]:
        if op.name == "pasm.call":
            name = op.attr_value("name")
            args = op.get_attr("args")
            if name not in macros:
                raise ValueError(f"未定义的宏 {name!r}")
            macro = macros[name]
            params = [e.value for e in macro.attrs["params"].elements]
            if len(args) != len(params):
                raise ValueError(f"宏 {name} 需要 {len(params)} 个参数，给了 {len(args)} 个")
            mapping = dict(zip(params, args))
            privates = macro.get_attr("privates") or {}
            for pname, psize in privates.items():
                mapping[pname] = cursor[0]
                cursor[0] += psize
            result: List[Operation] = []
            for bop in macro_ops(macro):
                result.extend(expand(_substitute_op(bop, mapping), cursor))
            return result
        return [op]

    from ir import make_region
    rebuilt = Operation("pasm.module", attrs=dict(module_op.attrs))
    rebuilt.regions = [make_region([])]
    cursor = [PRIVATE_BASE]  # 私有区地址分配游标（跨所有宏调用共享，保证不重叠）
    for op in module_ops(module_op):
        if op.name == "pasm.csu":
            new_csu = Operation("pasm.csu", attrs=dict(op.attrs))
            new_regions = []
            for region in op.regions:
                new_ops = []
                for bop in region.body.operations:
                    new_ops.extend(expand(bop, cursor))
                new_regions.append(make_region(new_ops))
            new_csu.regions = new_regions
            rebuilt.regions[0].body.append(new_csu)
        elif op.name == "pasm.macro":
            rebuilt.regions[0].body.append(op)
    return rebuilt


# ---------------------------------------------------------------------------
# lowering pass 2：expand_self（self 核号参数化展开）
# ---------------------------------------------------------------------------
def _expand_region(r: RegionAttr, k: int) -> RegionAttr:
    start = (r.start + k) if r.self_off else r.start
    return RegionAttr(start, r.length, False)


def _has_self(op: Operation) -> bool:
    return any(isinstance(v, RegionAttr) and v.self_off for v in op.attrs.values())


def _expand_op(op: Operation, k: int) -> Operation:
    new_attrs = dict(op.attrs)
    for key, v in new_attrs.items():
        if isinstance(v, RegionAttr):
            new_attrs[key] = _expand_region(v, k)
    return Operation(op.name, attrs=new_attrs)


def expand_self(module_op: Operation, num_cores: Optional[int]) -> Operation:
    """把含 self 的指令展开为每条核一份（就地展开到各 csu 的三个子块）。"""
    from ir import make_region
    if num_cores is None:
        for op in module_ops(module_op):
            if op.name == "pasm.csu":
                for unit in csu_units(op):
                    for bop in unit:
                        if _has_self(bop):
                            raise ValueError("使用了 self 但未声明 @@cores(N)")
        return module_op
    rebuilt = Operation("pasm.module", attrs=dict(module_op.attrs))
    rebuilt.regions = [make_region([])]
    for op in module_ops(module_op):
        if op.name == "pasm.csu":
            new_csu = Operation("pasm.csu", attrs=dict(op.attrs))
            new_regions = []
            for region in op.regions:
                new_ops = []
                for bop in region.body.operations:
                    if _has_self(bop):
                        for k in range(num_cores):
                            new_ops.append(_expand_op(bop, k))
                    else:
                        new_ops.append(bop)
                new_regions.append(make_region(new_ops))
            new_csu.regions = new_regions
            rebuilt.regions[0].body.append(new_csu)
        else:
            rebuilt.regions[0].body.append(op)
    return rebuilt


# ---------------------------------------------------------------------------
# 参考解释器
# ---------------------------------------------------------------------------
class Interpreter:
    def __init__(self, module_op: Operation):
        self.module = module_op
        self.csus: Dict[str, Operation] = {}
        self.order: List[str] = []
        for op in module_ops(module_op):
            if op.name == "pasm.csu":
                name = op.attr_value("name", "")
                self.csus[name] = op
                self.order.append(name)
        self.sm: Dict[int, int] = {}
        self.barriers = 0
        self.halted = False

    # ---- 内存 ----
    def rd_sm(self, addr: int) -> int:
        return self.sm.get(addr, 0) & WORD_MASK

    def wr_sm(self, addr: int, v: int) -> None:
        self.sm[addr] = v & WORD_MASK

    def read_region(self, r: RegionAttr) -> List[int]:
        return [self.rd_sm(r.start + i) for i in range(r.length)]

    def write_region(self, r: RegionAttr, vals: List[int]) -> None:
        for i, v in enumerate(vals):
            self.wr_sm(r.start + i, v)

    # ---- 运算单元（与 pasm.py 逐行一致）----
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
        if n == "ITOF":
            return _fb(float(struct.unpack("<i", struct.pack("<I", a & WORD_MASK))[0]))
        if n == "FTOI":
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
        ops = [op for unit in csu_units(csu) for op in unit]  # compute + copy + io 顺序拼接
        labels = csu.get_attr("labels") or {}
        pc = 0
        next_csu: Optional[str] = None
        while pc < len(ops):
            op = ops[pc]
            jumped = False
            opn = op.name
            if opn == "pasm.set":
                target = op.attrs["target"]
                val = op.attr_value("value")
                if isinstance(val, float):
                    val = _fb(val)
                self.write_region(target, [val])
            elif opn == "pasm.cp":
                src = op.attrs["src"]; dst = op.attrs["dst"]
                self.write_region(dst, self.read_region(src))
            elif opn == "pasm.op":
                op_name = op.attr_value("opcode")
                if "c" in op.attrs:  # 二元：a op b -> c，位宽签名 w1,w2->wo
                    a = op.attrs["a"]; b = op.attrs["b"]; c = op.attrs["c"]
                    w1 = op.attr_value("w1", "DWORD")
                    w2 = op.attr_value("w2", "DWORD")
                    wo = op.attr_value("wo", "DWORD")
                    mi1 = WIDTH_MASK.get(w1.upper(), WORD_MASK)
                    mi2 = WIDTH_MASK.get(w2.upper(), WORD_MASK)
                    mo = WIDTH_MASK.get(wo.upper(), WORD_MASK)
                    va = [v & mi1 for v in self.read_region(a)]
                    vb = [v & mi2 for v in self.read_region(b)]
                    vc = [self.do_op(op_name, va[i], vb[i]) & mo for i in range(c.length)]
                    self.write_region(c, vc)
                else:  # 一元：op src -> dst，位宽签名 win->wo
                    src = op.attrs["src"]; dst = op.attrs["dst"]
                    win = op.attr_value("win", "DWORD")
                    wo = op.attr_value("wo", "DWORD")
                    mi = WIDTH_MASK.get(win.upper(), WORD_MASK)
                    mo = WIDTH_MASK.get(wo.upper(), WORD_MASK)
                    v = self.read_region(src)[0] & mi
                    self.write_region(dst, [self.do_op(op_name, v, 0) & mo])
            elif opn == "pasm.parallel":
                opname = op.attr_value("opname")
                wo = op.attr_value("wo")
                count = op.attr_value("count")
                a = op.attrs["a"]; b = op.attrs["b"]; c = op.attrs["c"]
                width = WIDTH_BITS.get(wo.upper(), WORD_BITS)
                mask = (1 << width) - 1
                va = self.read_region(a); vb = self.read_region(b)
                vc = [self.do_op(opname, va[i], vb[i]) & mask for i in range(count)]
                self.write_region(c, vc)
            elif opn == "pasm.reduce":
                opname = op.attr_value("opname")
                win = op.attr_value("win"); wacc = op.attr_value("wacc")
                count = op.attr_value("count"); init = op.attr_value("init")
                src = op.attrs["src"]; dst = op.attrs["dst"]
                mask_acc = (1 << WIDTH_BITS.get(wacc.upper(), WORD_BITS)) - 1
                mask_in = (1 << WIDTH_BITS.get(win.upper(), WORD_BITS)) - 1
                elems = [v & mask_in for v in self.read_region(src)[:count]]
                opn_u = opname.upper()
                opu = {"SUM": "ADD", "PROD": "MUL", "FSUM": "FADD", "FPROD": "FMUL",
                       "FMIN": "FMIN", "FMAX": "FMAX"}.get(opn_u, opn_u)
                if init is not None:
                    acc = init & mask_acc
                elif opn_u in FLOAT_IDENTITY:
                    acc = FLOAT_IDENTITY[opn_u]
                elif opn_u in ("MIN", "AND"):
                    acc = mask_acc
                elif opn_u == "PROD":
                    acc = 1
                else:
                    acc = 0
                for e in elems:
                    acc = self.do_op(opu, acc, e) & mask_acc
                self.write_region(dst, [acc & mask_acc])
            elif opn == "pasm.jmp":
                pc = labels[op.attr_value("label")]
                jumped = True
            elif opn in ("pasm.bez", "pasm.bnez"):
                reg = op.attrs["region"]; lbl = op.attr_value("label")
                v = self.read_region(reg)[0]
                cond = (v == 0) if opn == "pasm.bez" else (v != 0)
                if cond:
                    pc = labels[lbl]
                    jumped = True
            elif opn == "pasm.faa":
                rd = op.attrs["r1"]; rs = op.attrs["r2"]
                v = (self.read_region(rd)[0] + self.read_region(rs)[0]) & WORD_MASK
                self.write_region(rd, [v])
            elif opn == "pasm.cas":
                ra = op.attrs["r1"]; rb = op.attrs["r2"]; rc = op.attrs["r3"]
                va = self.read_region(ra)[0]; vb = self.read_region(rb)[0]; vc = self.read_region(rc)[0]
                if va == vb:
                    self.write_region(ra, [vc])
            elif opn == "pasm.barrier":
                self.barriers += 1
            elif opn == "pasm.next":
                next_csu = op.attr_value("name")
            elif opn == "pasm.halt":
                self.halted = True
                return None
            else:
                raise RuntimeError(f"bad op {opn}")
            if not jumped:
                pc += 1
        if next_csu is not None:
            return next_csu
        idx = self.order.index(name)
        return self.order[idx + 1] if idx + 1 < len(self.order) else None


def run_src(src: str) -> Interpreter:
    """解析 + 检查 + 展开 + 执行，返回解释器。

    检查分两个阶段（对齐 impl/pasm.py 的 load()）：
      - 展开前：@macro 纯度检查（此时私有区 / 参数仍是符号名）；
      - 展开后：写独占 + @order_auto 检查（宏调用已内联、self 已具体化）。
    """
    from checker import verify_macro_purity, verify_order_auto, verify_write_exclusive
    module = parse(src)
    errors = verify_macro_purity(module)
    if errors:
        raise RuntimeError("验证失败:\n  " + "\n  ".join(errors))
    cores = module.attr_value("cores", None)
    module = inline_calls(module)
    module = expand_self(module, cores)
    errors = verify_write_exclusive(module) + verify_order_auto(module)
    if errors:
        raise RuntimeError("验证失败:\n  " + "\n  ".join(errors))
    interp = Interpreter(module)
    interp.run()
    return interp


def main(argv: List[str]) -> int:
    if len(argv) < 2:
        print("usage: python interpreter.py <file.pasm>")
        return 1
    with open(argv[1], "r", encoding="utf-8") as f:
        src = f.read()
    interp = run_src(src)
    print("halted. barriers =", interp.barriers)
    print("SM[0..15] =", [interp.rd_sm(i) for i in range(16)])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))