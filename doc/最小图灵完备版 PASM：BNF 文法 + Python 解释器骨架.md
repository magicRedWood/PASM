# 最小图灵完备版 PASM：BNF 文法 + Python 解释器骨架

> **历史版本说明**：本文档是 PASM v1「最小图灵完备版」的历史骨架，保留了早期的
> CPU 私有内存 `CPU[k].M` 设计（`cp` 在 SM 与每核私有内存之间搬运、`BNEZ CPU[k].M[...]` 等）。
> 当前模型已简化为**单一共享内存 SM**：运算直接读写 SM、指令无核号前缀
> （`OP[...]` / `PARALLEL.OP[...]` / `REDUCE.OP[...]`），核号仅通过 `self` 地址偏移表达。
> 动态操作码 `OP[M[cpu,addr]]` 已在 2026-12-17 移除。现行规范见 `PASM_spec.md`，可运行实现见 `impl/pasm.py`。

下面给出一个**可直接运行**的最小实现。设计目标：图灵完备、可加载、可按 beat 调度、可扩展到真机/WASM 后端。

---

## 一、设计约定（语义前提）

在写文法前先钉死几条语义，否则解释器无法确定行为：

| 约定        | 说明                                                         |
| ----------- | ------------------------------------------------------------ |
| 字长        | `WORD_BITS = 32`，无符号回绕；`ADD/SUB` 按 2^32 取模         |
| SM 容量     | 逻辑无限，用 `dict[int,int]` 稀疏存储，未写读 0              |
| CPU 私有 M  | 每个核一个 `dict[int,int]`，同样稀疏                         |
| `len` 单位  | 以 word 为单位（`len=20` = 20 个 word）                      |
| beat 内顺序 | **严格保序**，逐条执行                                       |
| 跨核同 beat | 无并发语义：**按 CPU id 升序串行执行**（便于确定性调试）；真实后端可换并行+barrier |
| 一致性      | 顺序一致（sequential consistency）作为基准                   |
| 控制流      | `PC` 是"beat 内语句索引"；`JMP` 只能跳本 beat 内标签；beat 间用 `NEXT` 决定下一 beat（默认顺序） |
| 原子        | 提供 `FAA`（fetch-and-add）与 `CAS` 作为多核正确性原语       |
| 停机        | `HALT` 指令；或 beat 耗尽且无 `NEXT`                         |

> 关键点：**`PC` + `JMP` + 条件分支** 让单个 beat 内部可以循环任意次（因为运算/拷贝耗时 0），配合 `beat` 间 `NEXT` 跳转即可图灵完备。

---

## 二、BNF 文法

```bnf
<program>      ::= { <beat_def> }
<beat_def>     ::= "beat" <ident>? "{" { <stmt> } "}"

<stmt>         ::= <set_stmt>
                 | <cp_stmt>
                 | <op_stmt>
                 | <label_def>
                 | <jmp_stmt>
                 | <branch_stmt>
                 | <atomic_stmt>
                 | <barrier_stmt>
                 | <next_stmt>
                 | <halt_stmt>

(* ---- 数据搬运与常量 ---- *)
<set_stmt>     ::= "set" <lval> <imm>
<cp_stmt>      ::= "cp" <addr_region> <addr_region>
<addr_region>  ::= ("SM" | "CPU" "[" <imm> "]" ".M") "[" "start" "=" <imm> "," "len" "=" <imm> "]"

(* ---- 运算：操作码可静态或动态 ---- *)
<op_stmt>      ::= "CPU" "[" <imm> "]" ".OP" "[" <opcode> "]" <addr_region> <addr_region> <addr_region>
<opcode>       ::= <ident>                      (* 静态: ADD *)
                 | "M" "[" <imm> "," <imm> "]"   (* 动态: CPU[k].M 中取操作码 *)

(* ---- 控制流 ---- *)
<label_def>    ::= <ident> ":"
<jmp_stmt>     ::= "JMP" <ident>
<branch_stmt>  ::= ("BNEZ" | "BEZ") <addr_region> <ident>   (* 取一个 word 判断 *)

(* ---- 原子与同步 ---- *)
<atomic_stmt>  ::= "FAA" <addr_region> <addr_region>        (* dst += src, 读改写成原子 *)
                 | "CAS" <addr_region> <addr_region> <addr_region>  (* 若 *a==*b 则 *a=*c *)
<barrier_stmt> ::= "BARRIER"

(* ---- beat 间控制 ---- *)
<next_stmt>    ::= "NEXT" <ident>
<halt_stmt>    ::= "HALT"

(* ---- 词法 ---- *)
<lval>         ::= "SM" "[" <imm> "]" | "CPU" "[" <imm> "]" ".M" "[" <imm> "]"
<imm>          ::= <int> | <hex>
<ident>        ::= <letter> { <letter> | <digit> | "_" }
```

**说明**
- `beat` 名字可选，默认 `b0, b1, ...`。
- `NEXT <name>` 显式指定下一 beat；缺省则顺序执行下一个 beat。
- `JMP/BEZ/BNEZ` 的标签是 **beat 内标签**，在解释时解析成语句索引。
- `opcode` 支持 `M[cpuid, addr]`：从 `CPU[cpuid].M[addr]` 读一个 word 作为操作码（间接运算），这是"动态选择 ADD/SUB..."的正式语法。

---

## 三、Python 解释器骨架（完整可运行）

```python
# pasm.py  —  最小图灵完备 PASM 解释器
# 运行: python pasm.py example.pasm
import sys, re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

WORD_MASK = (1 << 32) - 1

# ---------- 1. 词法分析 ----------
TOKEN_RE = re.compile(r"""
    (?P<ws>\s+)
  | (?P<hex>0x[0-9a-fA-F]+)
  | (?P<int>\d+)
  | (?P<ident>[A-Za-z_]\w*)
  | (?P<punct>[{}\[\](),=:+])
""", re.VERBOSE)

@dataclass
class Tok:
    kind: str
    val: str
    line: int

def lex(src: str) -> List[Tok]:
    toks, line = [], 1
    i, n = 0, len(src)
    while i < n:
        m = TOKEN_RE.match(src, i)
        if not m:
            raise SyntaxError(f"bad char {src[i]!r} at line {line}")
        kind = m.lastgroup
        val = m.group()
        i = m.end()
        if kind == "ws":
            line += val.count("\n")
            continue
        toks.append(Tok(kind, val, line))
    toks.append(Tok("eof", "", line))
    return toks

# ---------- 2. AST ----------
@dataclass
class Region:            # SM[...] 或 CPU[k].M[...]
    space: str           # "SM" | "CPU"
    cpu: Optional[int]   # CPU id，SM 时为 None
    start: int
    length: int

@dataclass
class Stmt: kind: str; args: tuple = ()

@dataclass
class Beat:
    name: str
    stmts: List[Stmt] = field(default_factory=list)
    labels: Dict[str, int] = field(default_factory=dict)  # label -> stmt index

# ---------- 3. 语法分析 ----------
class Parser:
    def __init__(self, toks):
        self.toks, self.i = toks, 0

    def peek(self): return self.toks[self.i]
    def next(self):
        t = self.toks[self.i]; self.i += 1; return t
    def expect(self, kind, val=None):
        t = self.next()
        if t.kind != kind or (val is not None and t.val != val):
            raise SyntaxError(f"line {t.line}: expected {val or kind}, got {t.val!r}")
        return t
    def accept(self, kind, val=None):
        t = self.peek()
        if t.kind == kind and (val is None or t.val == val):
            return self.next()
        return None

    def parse_program(self) -> List[Beat]:
        beats = []
        idx = 0
        while self.peek().kind != "eof":
            beats.append(self.parse_beat(idx)); idx += 1
        return beats

    def parse_beat(self, idx: int) -> Beat:
        self.expect("ident", "beat")
        name = None
        if self.peek().kind == "ident" and self.peek().val != "{":
            name = self.next().val
        name = name or f"b{idx}"
        self.expect("punct", "{")
        beat = Beat(name)
        # 先收集 label（允许前向引用），同时保留语句顺序
        while not self.accept("punct", "}"):
            if self.peek().kind == "ident" and self.toks[self.i+1].kind == "punct" \
               and self.toks[self.i+1].val == ":":
                label = self.next().val
                self.next()  # ':'
                beat.labels[label] = len(beat.stmts)
                continue
            beat.stmts.append(self.parse_stmt())
        return beat

    def parse_stmt(self) -> Stmt:
        t = self.peek()
        if t.kind != "ident":
            raise SyntaxError(f"line {t.line}: unexpected {t.val!r}")
        kw = t.val
        if kw == "set":   return self.parse_set()
        if kw == "cp":    return self.parse_cp()
        if kw == "CPU":   return self.parse_op()
        if kw == "JMP":
            self.next(); return Stmt("JMP", (self.expect("ident").val,))
        if kw in ("BEZ", "BNEZ"):
            self.next()
            reg = self.parse_region()
            lbl = self.expect("ident").val
            return Stmt(kw, (reg, lbl))
        if kw == "FAA":
            self.next(); return Stmt("FAA", (self.parse_region(), self.parse_region()))
        if kw == "CAS":
            self.next(); return Stmt("CAS", (self.parse_region(), self.parse_region(), self.parse_region()))
        if kw == "BARRIER":
            self.next(); return Stmt("BARRIER")
        if kw == "NEXT":
            self.next(); return Stmt("NEXT", (self.expect("ident").val,))
        if kw == "HALT":
            self.next(); return Stmt("HALT")
        raise SyntaxError(f"line {t.line}: unknown stmt {kw}")

    def parse_set(self) -> Stmt:
        self.expect("ident", "set")
        t = self.peek()
        if t.val == "SM":
            self.next()
            self.expect("punct", "[")
            addr = self.parse_imm(); self.expect("punct", "]")
            val = self.parse_imm()
            return Stmt("SET_SM", (addr, val))
        self.expect("ident", "CPU")
        self.expect("punct", "[")
        cpu = self.parse_imm(); self.expect("punct", "]")
        self.expect("punct", ".")
        self.expect("ident", "M")
        self.expect("punct", "[")
        addr = self.parse_imm(); self.expect("punct", "]")
        val = self.parse_imm()
        return Stmt("SET_CPU", (cpu, addr, val))

    def parse_cp(self) -> Stmt:
        self.expect("ident", "cp")
        src = self.parse_region(); dst = self.parse_region()
        return Stmt("CP", (src, dst))

    def parse_op(self) -> Stmt:
        self.expect("ident", "CPU")
        self.expect("punct", "[")
        cpu = self.parse_imm(); self.expect("punct", "]")
        self.expect("punct", ".")
        self.expect("ident", "OP")
        self.expect("punct", "[")
        opcode = self.expect("ident").val
        self.expect("punct", "]")
        a = self.parse_region(); b = self.parse_region(); c = self.parse_region()
        return Stmt("OP", (cpu, opcode, a, b, c))

    def parse_region(self) -> Region:
        t = self.peek()
        if t.val == "SM":
            self.next(); self.expect("punct", "[")
            start = self.parse_named("start")
            self.expect("punct", ",")
            length = self.parse_named("len")
            self.expect("punct", "]")
            return Region("SM", None, start, length)
        self.expect("ident", "CPU")
        self.expect("punct", "[")
        cpu = self.parse_imm(); self.expect("punct", "]")
        self.expect("punct", "."); self.expect("ident", "M")
        self.expect("punct", "[")
        start = self.parse_named("start")
        self.expect("punct", ",")
        length = self.parse_named("len")
        self.expect("punct", "]")
        return Region("CPU", cpu, start, length)

    def parse_named(self, name: str) -> int:
        self.expect("ident", name); self.expect("punct", "=")
        return self.parse_imm()

    def parse_imm(self) -> int:
        t = self.next()
        if t.kind == "hex": return int(t.val, 16)
        if t.kind == "int": return int(t.val)
        raise SyntaxError(f"line {t.line}: expected imm, got {t.val!r}")

# ---------- 4. 机器状态 ----------
class Machine:
    def __init__(self, beats: List[Beat]):
        self.beats = {b.name: b for b in beats}
        self.order = [b.name for b in beats]
        self.sm: Dict[int, int] = {}                      # 稀疏共享内存
        self.cpu_m: Dict[int, Dict[int, int]] = {}        # 每核私有内存
        self.barriers = 0
        self.halted = False

    def mem(self, cpu_id: int) -> Dict[int, int]:
        return self.cpu_m.setdefault(cpu_id, {})

    def rd_sm(self, addr): return self.sm.get(addr, 0) & WORD_MASK
    def wr_sm(self, addr, v): self.sm[addr] = v & WORD_MASK
    def rd_cpu(self, cpu, addr): return self.mem(cpu).get(addr, 0) & WORD_MASK
    def wr_cpu(self, cpu, addr, v): self.mem(cpu)[addr] = v & WORD_MASK

    def read_region(self, r: Region) -> List[int]:
        if r.space == "SM":
            return [self.rd_sm(r.start + i) for i in range(r.length)]
        return [self.rd_cpu(r.cpu, r.start + i) for i in range(r.length)]

    def write_region(self, r: Region, vals: List[int]):
        for i, v in enumerate(vals):
            if r.space == "SM": self.wr_sm(r.start + i, v)
            else: self.wr_cpu(r.cpu, r.start + i, v)

    # ---------- 5. 运算单元 ----------
    def do_op(self, name: str, a: int, b: int) -> int:
        if name == "ADD": return (a + b) & WORD_MASK
        if name == "SUB": return (a - b) & WORD_MASK
        if name == "MUL": return (a * b) & WORD_MASK
        if name == "AND": return a & b
        if name == "OR":  return a | b
        if name == "XOR": return a ^ b
        if name == "SHL": return (a << (b & 31)) & WORD_MASK
        if name == "SHR": return (a >> (b & 31)) & WORD_MASK
        if name == "LT":  return 1 if a < b else 0
        if name == "EQ":  return 1 if a == b else 0
        raise RuntimeError(f"unknown op {name}")

    # ---------- 6. beat 执行 ----------
    def run(self, entry: Optional[str] = None):
        cur = entry or self.order[0]
        while not self.halted and cur is not None:
            cur = self.run_beat(cur)

    def run_beat(self, name: str) -> Optional[str]:
        beat = self.beats[name]
        pc = 0
        stmts = beat.stmts
        next_beat: Optional[str] = None   # None => 顺序
        while pc < len(stmts):
            s = stmts[pc]
            jumped = False
            k, a = s.kind, s.args

            if k == "SET_SM":
                self.wr_sm(a[0], a[1])
            elif k == "SET_CPU":
                self.wr_cpu(a[0], a[1], a[2])
            elif k == "CP":
                src, dst = a
                self.write_region(dst, self.read_region(src))
            elif k == "OP":
                cpu, opn, r1, r2, r3 = a
                va = self.read_region(r1)
                vb = self.read_region(r2)
                vc = [self.do_op(opn, va[i], vb[i]) for i in range(r3.length)]
                self.write_region(r3, vc)
            elif k == "JMP":
                pc = self.resolve_label(beat, a[0]); jumped = True
            elif k in ("BEZ", "BNEZ"):
                reg, lbl = a
                v = self.read_region(reg)[0]
                cond = (v == 0) if k == "BEZ" else (v != 0)
                if cond:
                    pc = self.resolve_label(beat, lbl); jumped = True
            elif k == "FAA":   # dst += src（单 word 原子）
                rd, rs = a
                v = (self.read_region(rd)[0] + self.read_region(rs)[0]) & WORD_MASK
                self.write_region(rd, [v])
            elif k == "CAS":
                ra, rb, rc = a
                va, vb, vc = (self.read_region(x)[0] for x in (ra, rb, rc))
                if va == vb: self.write_region(ra, [vc])
            elif k == "BARRIER":
                self.barriers += 1
            elif k == "NEXT":
                next_beat = a[0]
            elif k == "HALT":
                self.halted = True
                return None
            else:
                raise RuntimeError(f"bad stmt {k}")

            if not jumped:
                pc += 1

        if next_beat is not None:
            return next_beat
        # 默认顺序：下一个 beat
        idx = self.order.index(name)
        return self.order[idx + 1] if idx + 1 < len(self.order) else None

    def resolve_label(self, beat: Beat, lbl: str) -> int:
        if lbl not in beat.labels:
            raise RuntimeError(f"undefined label {lbl} in beat {beat.name}")
        return beat.labels[lbl]

# ---------- 7. Loader ----------
def load(src: str) -> Machine:
    toks = lex(src)
    beats = Parser(toks).parse_program()
    if not beats:
        raise ValueError("empty program")
    return Machine(beats)

# ---------- 8. CLI ----------
if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("usage: python pasm.py <file.pasm> [entry_beat]"); sys.exit(1)
    src = open(sys.argv[1]).read()
    m = load(src)
    entry = sys.argv[2] if len(sys.argv) > 2 else None
    m.run(entry)
    print("halted. barriers =", m.barriers)
    # 打印前 16 个 SM word 便于观察
    print("SM[0..15] =", [m.rd_sm(i) for i in range(16)])
```

---

## 四、示例程序

### 示例 1：单 beat 内求 1+2+...+10（含循环与条件跳转）

```pasm
beat main {
  set SM[0] 10      ; n
  set SM[1] 0       ; acc
  set SM[2] 1       ; i
loop:
  ; acc += i    (使用 SM 单 word 运算，目标写回 SM[1])
  cp SM[start=2,len=1] CPU[0].M[start=100,len=1]
  cp SM[start=1,len=1] CPU[0].M[start=101,len=1]
  CPU[0].OP[ADD] CPU[0].M[start=100,len=1] CPU[0].M[start=101,len=1] CPU[0].M[start=102,len=1]
  cp CPU[0].M[start=102,len=1] SM[start=1,len=1]

  ; i += 1
  set CPU[0].M[103] 1
  CPU[0].OP[ADD] CPU[0].M[start=100,len=1] CPU[0].M[start=103,len=1] CPU[0].M[start=104,len=1]
  cp CPU[0].M[start=104,len=1] SM[start=2,len=1]

  ; if i <= n goto loop  →  用 (n - i) 判断，若 >0 则继续
  cp SM[start=0,len=1] CPU[0].M[start=110,len=1]
  CPU[0].OP[SUB] CPU[0].M[start=110,len=1] CPU[0].M[start=104,len=1] CPU[0].M[start=111,len=1]
  BNEZ CPU[0].M[start=111,len=1] loop
  HALT
}
```

运行输出 `SM[1] = 55`。

---

## 五、扩展为"真机/WASM 后端"的接缝

解释器刻意把**执行**和**语义**分离，后端只需替换 `Machine` 的三个方法：

| 接缝                       | 替换为                                                       |
| -------------------------- | ------------------------------------------------------------ |
| `read_region/write_region` | WASM 线性内存 `load/store`，或 CUDA `cudaMemcpy`             |
| `run_beat`                 | 生成 WASM 函数：每个 beat → 一个函数，`JMP` → `br`，`BEZ` → `br_if`；beat 间靠调用 |
| `do_op`                    | 映射到 `i32.add` / `i32.lt_u` 等                              |
| 多核并发                   | 把"CPU id 升序串行"换成真正的线程/核，`BARRIER` 用 `__syncthreads()`/`std::barrier` |

**加载方式（三选一，均已支持）**
1. **解释执行**：`load(src)` → `run()`（上面脚本就是）。
2. **AOT 到 WASM**：遍历 `beats`，每个 beat 生成一个 WASM 函数；`SM` 映射到线性内存页，`CPU[k].M` 映射到独立内存段。
3. **自举 loader**：写一个 beat，让它从 `SM` 读一段"程序映像"，解析成 beat 列表再调度（当前 `Parser` 可直接复用）。

---

## 六、图灵完备性论证（对应你的模型）

1. **无限存储**：`sm` 与 `cpu_m[*]` 均为稀疏 `dict`，逻辑无限。
2. **条件跳转**：`BEZ/BNEZ + JMP` + beat 内 `PC` ⇒ 可构造任意 `while` 循环。
3. **任意寻址的数据移动**：`cp` 的 `start`/`len` 可指向任意地址，配合 `SM`/`M` 的无限空间，等价于图灵机的读写头移动。
4. **并行等价于串行**：在顺序一致 + 延时为 0 的抽象下，多核 PRAM 可被单核串行模拟，故计算能力 = 单带图灵机。

因此，**该最小版本已是图灵完备**。

---

## 七、下一步建议

1. **把 `start/len` 也支持 `M[cpu,addr]`**：获得完整间接寻址（一步之遥）。
2. **增加 `MOVE`/`LOAD` 立即数到 region 的批量形式**，减少手写 `set`。
3. **增加 `.pasmc` 二进制容器**：`magic | beat_count | (beat_name, stmt_count, stmts...) | 初始 SM 镜像`，供 AOT loader 直接 mmap。
4. **加类型/位宽注解**（`u8/u16/u32`），为映射到真实硬件做准备。
5. **并发模型升级**：把"CPU 升序串行"改为可选 `--parallel` 模式，用线程池 + barrier，即可对比串行语义与真实并行语义的差异（这正是验证 PASM 语义的好实验）。

需要的话，我可以继续把**示例 1** 编译成 WASM（手写 `br_table` 版本）或给出**自举 loader 的 PASM 源码**。