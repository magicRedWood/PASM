# -*- coding: utf-8 -*-
"""
MLIR 风格的核心 IR 框架（Python 实现）。

模仿 MLIR 的核心抽象：
  - Attr / Type ：属性与类型
  - Operation / Block / Region ：操作 / 基本块 / 区域
  - Dialect ：方言（op 命名空间 + verifier 分派）
  - Value ：SSA 值（OpResult / BlockArgument）

说明：这是「结构上模仿 MLIR」的探索性实现，用于验证 PASM 的语义能否在
dialect 风格下无损保留；非 LLVM/MLIR 官方实现。
"""

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple


# ---------------------------------------------------------------------------
# 属性 Attr
# ---------------------------------------------------------------------------
class Attr:
    """属性基类。"""


@dataclass(frozen=True)
class IntAttr(Attr):
    value: int

    def __repr__(self):
        return str(self.value)


@dataclass(frozen=True)
class StrAttr(Attr):
    value: str

    def __repr__(self):
        return f'"{self.value}"'


@dataclass(frozen=True)
class BoolAttr(Attr):
    value: bool

    def __repr__(self):
        return "true" if self.value else "false"


@dataclass(frozen=True)
class FloatAttr(Attr):
    value: float

    def __repr__(self):
        return repr(self.value)


@dataclass(frozen=True)
class ArrayAttr(Attr):
    elements: Tuple[Attr, ...]

    def __repr__(self):
        return "[" + ", ".join(map(repr, self.elements)) + "]"


@dataclass(frozen=True)
class RegionAttr(Attr):
    """内存区域描述符：对应 PASM 的 SM[start,len]。

    MLIRPASM 的核心设计选择：内存区域建模为 **attribute（描述符）**，而非
    SSA memref + load/store。这样「显式内存 + 写独占」的语义在描述符层保留，
    verifier 可直接对区域做重叠检查（写独占 / order_auto），无需 SSA 化。
    """
    start: Any = 0             # 起始地址（int 或块参数名 str）
    length: int = 1
    self_off: bool = False     # 地址是否含 +self 偏移

    def __repr__(self):
        return f"SM[start={self.start},len={self.length}]"


# ---------------------------------------------------------------------------
# 类型 Type
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Type:
    name: str

    def __repr__(self):
        return self.name


I32 = Type("i32")
F32 = Type("f32")
INDEX = Type("index")


# ---------------------------------------------------------------------------
# SSA 值 Value
# ---------------------------------------------------------------------------
@dataclass
class OpResult:
    """op 的结果（SSA 值）。"""
    op: "Operation"
    index: int
    type: Type = field(default=INDEX)

    def __repr__(self):
        return f"%{id(self) & 0xffff}"


@dataclass
class BlockArgument:
    """块的参数（SSA 值），用于 function-like op 的形参。"""
    block: "Block"
    index: int
    type: Type = field(default=INDEX)

    def __repr__(self):
        return f"%arg{self.index}"


# ---------------------------------------------------------------------------
# Operation / Block / Region
# ---------------------------------------------------------------------------
@dataclass
class Operation:
    name: str
    operands: List[Any] = field(default_factory=list)   # SSA 值引用
    results: List[OpResult] = field(default_factory=list)
    attrs: Dict[str, Attr] = field(default_factory=dict)
    regions: List["Region"] = field(default_factory=list)
    parent: Optional["Block"] = None

    def get_attr(self, name: str, default: Any = None) -> Any:
        return self.attrs.get(name, default)

    def attr_value(self, name: str, default: Any = None) -> Any:
        a = self.attrs.get(name)
        return a.value if isinstance(a, (IntAttr, StrAttr, BoolAttr, FloatAttr)) else (a if a is not None else default)

    def walk(self, callback: Callable[["Operation"], None]) -> None:
        """遍历本 op 及嵌套 region 内的所有 op（先序）。"""
        callback(self)
        for region in self.regions:
            for block in region.blocks:
                for op in block.operations:
                    op.walk(callback)

    def __repr__(self):
        return f"<{self.name} {self.attrs}>"


@dataclass
class Block:
    operations: List[Operation] = field(default_factory=list)
    arguments: List[BlockArgument] = field(default_factory=list)
    parent: Optional["Region"] = None

    def append(self, op: Operation) -> Operation:
        op.parent = self
        self.operations.append(op)
        return op


@dataclass
class Region:
    blocks: List[Block] = field(default_factory=list)
    parent: Optional[Operation] = None

    @property
    def body(self) -> Block:
        """单块 region 的 body（PASM 的 beat / block 均为单块 region）。"""
        if not self.blocks:
            self.blocks.append(Block(parent=self))
        return self.blocks[0]


def make_region(ops: List[Operation]) -> Region:
    region = Region()
    region.body.operations.extend(ops)
    return region


# ---------------------------------------------------------------------------
# Dialect
# ---------------------------------------------------------------------------
class Dialect:
    """方言：op 命名空间 + 验证分派。"""
    name: str = ""

    def op_fullname(self, op_name: str) -> str:
        return f"{self.name}.{op_name}"

    def verify_op(self, op: Operation) -> List[str]:
        """验证单个 op（子类覆盖）。"""
        return []

    def verify(self, op: Operation) -> List[str]:
        """递归验证 op 树。"""
        errors: List[str] = []
        errors.extend(self.verify_op(op))
        for region in op.regions:
            for block in region.blocks:
                for child in block.operations:
                    errors.extend(self.verify(child))
        return errors


# ---------------------------------------------------------------------------
# MLIR 风格文本打印
# ---------------------------------------------------------------------------
def _attr_str(attrs: Dict[str, Attr]) -> str:
    if not attrs:
        return ""
    parts = [f"{k} = {v!r}" for k, v in attrs.items()]
    return " {" + ", ".join(parts) + "}"


def print_ir(op: Operation, indent: int = 0) -> str:
    """把 op 树打印成 MLIR 风格文本。"""
    pad = "  " * indent
    lines = [f"{pad}{op.name}{_attr_str(op.attrs)}"]
    if op.regions:
        lines[-1] += " {"
        for region in op.regions:
            for block in region.blocks:
                for child in block.operations:
                    lines.append(print_ir(child, indent + 1))
        lines.append(f"{pad}}}")
    return "\n".join(lines)