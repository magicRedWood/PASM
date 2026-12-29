# note4：note3 落地设计（TB/MB 时空重构 + Go 工具链）

> 承接 `notes/note3.md`。本文档把 note3 的「重大重构」落到可实现的文法、语义与工具链设计，
> 供评审后逐步落地。状态：**设计稿**。

---

## 0. 决策汇总（已与用户确认）

| # | 决策点 | 结论 |
|---|--------|------|
| D1 | TB 与 CSU 的关系 | **TB 取代 CSU 时间模型**：指令级 `TB[start=,len=]` 为唯一时间表达；删除时隙(1ps)、`@task_tick_count`、`@start_at_offset`、`compute/copy/io` 三子块；τ = 1ns 为新基准 |
| D2 | 多输入操作数 | **`IN` 子句并列多个 MB**：`IN MB[a] MB[b] OUT MB[c]` |
| D3 | MB 寻址与位宽 | **字节寻址 + `len` 隐含位宽**：MB 的 `start`/`len` 均为字节；操作数位宽由 `len` 决定（1/2/4/8 字节 → 8/16/32/64 位） |
| D4 | spec / impl | **`@@spec` 声明接口 + cc 校验**：spec 声明宏签名（IN/OUT/TB），impl 提供 body，cc 校验 impl 满足 spec |
| D5 | Go 工具链范围 | **先做 note3 新模型 MVP**：TB/MB/OP/cp/set/@macro/spec-impl + cc 检查 + emulator；PARALLEL/REDUCE/self/控制流/order_auto/链接(PASMfile) 暂缓 |

---

## 1. 语言模型

### 1.1 时间块 TB（TIMEBLOCK）

- 单位时间周期 **τ = 1ns**；时间轴为整数 τ 网格。
- `TB[start=t, len=n]`：一个从 t 开始、持续 n 个 τ 的**连续时间块**，t、n 为非负整数。
- **读时刻**：指令在时间块起点 t 的**上升沿**读入 IN 数据（瞬时）。
- **写时刻**：指令在时间块终点 t+n 的**下降沿**写出 OUT 数据（瞬时）。
- `TB[start=t, len=0]`：**零时指令**——只有起点、无持续，读写都在 t 瞬时完成。
- TB 可省略，缺省 `TB[start=0, len=0]`（零时指令）。

### 1.2 内存块 MB（MEMORYBLOCK）

- 单位空间 = **1 字节（8bit）**；`MB[start=a, len=n]` 是起始字节地址 a、长度 n 字节的**连续内存块**。
- `len` 隐含操作数位宽：`len=1`→8 位、`len=2`→16 位、`len=4`→32 位、`len=8`→64 位。
  MVP 仅支持这四种长度，其他 `len` 由 checker 报错。
- 连续性假设：内存块必须连续（使指令简洁；可能带来性能损失，属后端问题）。

### 1.3 基础指令形式

```
TB[start=10,len=1] OP[ADD] IN MB[start=1024,len=4] MB[start=1028,len=4] OUT MB[start=2048,len=4]
```

三类基础指令（对应 note1 issue01「仅保留计算 / 拷贝 / 设置」）：

- **计算** `OP[op] IN MB... OUT MB...`：读 IN 各 MB，运算，写 OUT MB。
  - 二元：`OP[ADD] IN MB[a] MB[b] OUT MB[c]`
  - 一元：`OP[NOT] IN MB[a] OUT MB[c]`（IN 只给一个 MB）
- **拷贝** `cp IN MB[src] OUT MB[dst]`：把 src 逐字节拷到 dst（len 相等）。
- **设置** `set <const> OUT MB[dst]`：把常量写入 dst。

操作码沿用现有操作码表（整数 `ADD/SUB/MUL/DIV/MOD/AND/OR/XOR/SHL/SHR/LT/LE/GT/GE/EQ/NE/MIN/MAX`，
浮点 `FADD/.../FTOI`，位操作 `NOT/NEG/ABS/POPC/CLZ`），但**位宽不再由 `(w1,w2->wo)` 签名指定，
改由各 MB 的 `len` 隐含**。

### 1.4 伪零时假设与执行语义（形式化）

- **伪零时假设**：单条指令的读、计算、写实际耗时 ≈ 0（相对 τ 可忽略，但非严格 0）。
- **推论**：任意多条指令**串行**执行，总耗时仍为 0；只有把指令放进 `len>0` 的时间块，其耗时才非 0。
- **形式化执行语义**（emulator 的确定性模型）：
  - 每条指令 I：读时刻 `r(I) = start`，提交（写）时刻 `c(I) = start + len`（`len=0` 时 `c(I)=start`）。
  - 值可见性：指令 I 读地址 a 得到的值 = 所有「`c(J) ≤ r(I)` 且写 a」的指令 J 中 `c` 最大者；
    若同一 `c` 有多个写重叠 → 非法（写独占）。
  - 该规则自然统一两类情形：
    - **零时串行链**：A(len=0) 写 → B(len=0) 读，`c(A)=r(B)`，B 看到 A 的新值（串行序成立）。
    - **同 TB 并行**：A、B 同 `start` 且 `len>0`，`c(A)>r(B)`，B 读不到 A 的写（读旧值，对应
      「写入瞬间不可读」）。
- **emulator 调度**：按 `c(I)` 升序（`c` 相同按程序书写序）逐条「读→算→提交写」，内存未初始化地址读为 0。

### 1.5 宏指令 `@macro`

`@macro` 仍存在，是「从一组 MB 到另一组 MB」的**纯函数**。签名与实现分离：

```
; spec（接口签名，无 body）
@@spec
@macro add3 OP[ADD] IN MB[a,len=4] MB[b,len=4] OUT MB[c,len=4] TB[len=0]

; impl（签名 + body）
@macro add3 OP[ADD] IN MB[a,len=4] MB[b,len=4] OUT MB[c,len=4] TB[len=0] {
    TB[start=10,len=1] OP[ADD] IN MB[a] MB[b] OUT MB[c]
}
```

- 签名里 IN/OUT 的 `MB[name,len=w]` 声明**符号参数**（名字 + 位宽）；body 内用 `MB[name]`
  引用（省略 start/len，由签名代入）。
- 宏体内部存储为**私有存储**（`@private name = size`，size 单位字节），既有读又有写，
  每次调用展开分配独立地址。
- **宏纯度规则**（cc 静态检查，沿用现有 in/out 纯度语义）：
  1. 只读 IN 参数、只写 OUT 参数与私有区；
  2. 禁止硬编码全局 MB 地址（body 内 MB 只引用符号名或 `@private`）。
- **宏调用（镜像签名）**：程序体 / 其他宏里用 `@name IN MB[...] ... OUT MB[...]` 调用，实参按 IN/OUT
  顺序绑定到签名的符号参数：

  ```
  TB[start=10,len=1] @add3 IN MB[start=100,len=4] MB[start=200,len=4] OUT MB[start=300,len=4]
  ```

  加载时把 body 里的 `MB[a]/MB[b]/MB[c]` 替换为实参地址、`@private` 分配独立地址，再内联展开。
- 宏调用的时间语义：宏展开为原子指令组合，在调用处的 TB 内执行；`TB[len=0]` 的宏 = 零时宏。

### 1.6 spec / impl 双格式

- `@@spec` 是**文件级标注**，标记该文件为 spec（接口声明）。
- **spec 文件**：只含一组 `@macro` 签名（无 body），声明「做什么」——接口契约。
- **impl 文件**：提供 `@macro` 的签名 + body，是「怎么做」。
- **cc 校验**：对每个 spec 宏，存在同名 impl 宏且签名一致（OP 名、IN 数/各 len、OUT 数/各 len、TB len），
  且 impl body 通过宏纯度检查。spec 是声明，impl 是满足声明的实现。

---

## 2. 文法（EBNF 草案）

```
<program>          ::= { <top-level> }

<top-level>        ::= <file-annotation>
                     | <macro-def>
                     | <stmt>

<file-annotation>  ::= "@@" IDENT [ "(" <arg-list> ")" ]
                        ; @@spec 标记 spec 文件

<macro-def>        ::= "@macro" IDENT <macro-sig> [ <macro-body> ]
<macro-sig>        ::= "OP" "[" IDENT "]" "IN" <mb-sig-list> "OUT" <mb-sig-list> <tb-sig>
<macro-body>       ::= "{" { <stmt> } "}"

<mb-sig-list>      ::= <mb-sig> { <mb-sig> }
<mb-sig>           ::= "MB" "[" IDENT "," "len" "=" <imm> "]"   ; 符号参数名 + 位宽
<tb-sig>           ::= "TB" "[" "len" "=" <imm> "]"             ; 宏时间长度（0/1/n）

<stmt>             ::= [ <tb> ] <core-stmt>
<tb>               ::= "TB" "[" "start" "=" <imm> "," "len" "=" <imm> "]"

<core-stmt>        ::= <op-stmt> | <cp-stmt> | <set-stmt> | <macro-call>
<op-stmt>          ::= "OP" "[" IDENT "]" "IN" <mb-list> "OUT" <mb-list>
<cp-stmt>          ::= "cp" "IN" <mb-list> "OUT" <mb-list>
<set-stmt>         ::= "set" <value> "OUT" <mb-list>
<macro-call>       ::= "@" IDENT "IN" <mb-list> "OUT" <mb-list>

<mb-list>          ::= <mb> { <mb> }
<mb>               ::= "MB" "[" "start" "=" <addr> "," "len" "=" <imm> "]"   ; 普通语句
                    | "MB" "[" IDENT "]"                                      ; 宏 body 内符号引用

<addr>             ::= <imm> | IDENT
<value>            ::= INT | HEX | FLOAT
<imm>              ::= INT | HEX
<arg-list>         ::= <arg> { "," <arg> }
<arg>              ::= IDENT | INT | HEX | FLOAT

<comment>          ::= ";" { <any-char-except-newline> }
```

> 注：note3 里宏签名写作 `IN MB[] OUT MB[] TB[,len=0|1|n]`，是「有输入/输出、时间长度取 0/1/n」
> 的示意；本文法把它精确化为「`MB[name,len=w]` 声明符号参数 + `TB[len=n]` 声明时间长度」。
> 若评审有不同意图，仅需改宏签名这一处文法。

---

## 3. cc（检查 + 链接）

`cc` 是编译前端：做语法解析、静态检查与（后续）链接。MVP 范围如下。

### 3.1 检查项

1. **语法/词法**：合法 token、合法指令、`len ∈ {1,2,4,8}`、`start/len` 非负。
2. **宏纯度**：body 只读 IN 参数、只写 OUT 参数与 `@private`；禁止硬编码 MB 地址；引用已声明符号。
3. **spec/impl 一致性**：每个 spec 宏在 impl 中同名且签名逐项一致。
4. **写独占（时空）**：对任意两条指令 I≠J，若提交时刻 `c(I)==c(J)` 且 OUT MB 字节区间重叠 → 报冲突。
   （旧模型「每子块单写」退化为「同一时刻单写」，跨时刻允许同一地址多次写。）

### 3.2 链接（MVP 边界）

note3 说「cc 用检查和链接」。MVP 先做**宏合并链接**：把多个 impl 文件的 `@macro` 定义合并进主文件
（两遍解析 + 同名冲突检测），并做 spec/impl 校验。**beat/CSU 的时空对齐合并**（note2 矛盾 3）
仍在 TB 模型下重新设计，暂缓——MVP 不含跨文件「时间轴对齐」。

### 3.3 CLI

```
cc check <file.pasm>...                 ; 语法 + 纯度 + 写独占 + spec/impl 一致性
cc link <main.pasm> <lib.pasm>... -o <out.pasm>   ; 宏合并链接（输出新源文件）
```

---

## 4. emulator（仿真）

- 读入单个 PASM 源（impl，宏已内联展开），按 §1.4 形式化语义执行。
- 调度：按提交时刻 `c(I)=start+len` 升序；`c` 相同按书写序；逐条「读→算→提交写」。
- 内存：字节寻址的字节数组（MVP 直接按 `len` 掩码做定宽算术）。
- CLI：

```
emulator <file.pasm> [entry]            ; 打印 halt 状态与 MB 内容
```

（MVP 无控制流/HALT，`entry` 与停机语义简化：执行完所有指令即停。）

---

## 5. Go 项目结构

新建 `go/` 目录（不改动现有 Python `impl/`、`MLIRPASM/`，二者作为旧版保留对照）：

```
go/
  go.mod                      ; module pasm
  cmd/cc/main.go              ; cc 检查 + 链接
  cmd/emulator/main.go        ; 仿真器
  internal/pasm/
    token.go                  ; token 种类
    lexer.go                  ; 词法
    ast.go                    ; AST（Program/Macro/Stmt/TB/MB）
    parser.go                 ; 语法
    checker.go                ; 纯度 + spec/impl + 写独占
    emulator.go               ; 时序仿真
    linker.go                 ; 宏合并链接
    *_test.go                 ; 单元测试
  sample/                     ; 示例（含 spec/impl 对）
```

理由：单 module、`internal/pasm` 共享包 + 两个 `cmd` 二进制，符合 Go 惯例；编译产物是两个小二进制，
启动快、迭代快，契合 note3「加快迭代和快速编译执行」的诉求。

---

## 6. MVP 范围与边界（暂缓项 → 已全部补齐）

> 2026-12-25 更新：§6 原列「暂缓项」已全部补齐，各特性的设计决策见 §9。
> 剩余边界：QWORD 整数 64 位运算（`len=8` 语法已支持，整数算术已覆盖）、浮点异宽归约（要求 w==wacc）、
> 循环内 len>0 的时间语义（见 §9.4 已知简化）。

---

## 7. 与现有实现的对照（迁移映射）

| 旧（impl/pasm.py） | 新（Go） |
|--------------------|----------|
| `SM[start=..,len=..]`（32 位字寻址） | `MB[start=..,len=..]`（字节寻址，len 隐含位宽） |
| `OP[ADD(BYTE,BYTE->BYTE)]` 位宽签名 | `OP[ADD]`，位宽由 MB `len` 隐含 |
| `cp src dst`（位置参数） | `cp IN MB[src] OUT MB[dst]` |
| `set SM[addr] val` | `set <val> OUT MB[dst]` |
| CSU + compute/copy/io + 时隙(1ps) + @task_tick_count/@start_at_offset | TB[start=,len=]（τ=1ns） |
| `@macro name(in a, in b, out c)` | `@macro name OP[op] IN MB[a,len=w] ... OUT MB[c,len=w] TB[len=n]` |
| 单一源格式 | `@@spec`（接口）/ impl（实现）双格式 |
| 写独占（每子块单写） | 写独占（同一提交时刻单写，时空化） |

---

## 8. 待评审 / 开放问题

1. ~~宏签名里 `start` 是否给出~~（已定：签名只给名字+位宽，start 在调用点传具体地址）。
   ~~宏调用点语法~~（已定：`@name IN MB[...] ... OUT MB[...]`，镜像签名）。
2. **`set` 的书写顺序**：本文取 `set <const> OUT MB[dst]`（OUT 在末，与 OP/cp 一致）；如需
   `set OUT MB[dst] <const>` 或 `set MB[dst] <const>` 仅改一处文法。
3. **操作码位宽规则**：本文约定算术类 IN/OUT 同宽、`len=8` 先支持整数 64 位运算；是否要支持
   「异宽」（如 MUL 8bit×8bit→16bit）留作后续，MVP 先强制同宽。
4. **未初始化读**：emulator 读未写地址返回 0（与旧 SM 一致）；是否要 cc 做「读前必写」静态检查
   作为硬约束，待定。

---

## 9. 补齐暂缓特性的设计决策（2026-12-25）

### 9.1 f64

- `len=8` 浮点：算术/比较（`FADD`…`FGE`）按输入宽分派——`len=4`→f32、`len=8`→f64；
  `set <float> OUT MB[len=8]` 写 f64 位模式；`ITOF` 输出 4/8 字节、`FTOI` 输入 4/8 字节。

### 9.2 PARALLEL.OP / REDUCE.OP

- `PARALLEL.OP[op,count=N] IN MB[a,len=N·w] MB[b,len=N·w] OUT MB[c,len=N·w]`——**元素宽 w = len/count**（∈{1,2,4,8}），逐元素 `op`。
- `REDUCE.OP[op,count=N,init?] IN MB[src,len=N·w] OUT MB[dst,len=wacc]`——元素宽 w = src.len/count，累加器宽 wacc = dst.len；
  整数可加宽（如 1 字节元素 → 2 字节累加器），浮点归约要求 w == wacc。

### 9.3 self / @@cores

- `@@cores(N)` 声明核数；`MB[start=base+self,len=w]` 加载期展开为核 0..N-1 各一份（地址 +k），
  展开后再做写独占与 @order_auto 检查。

### 9.4 控制流与原子同步

- 顶层标签 `name:` + `JMP` / `BEZ MB label` / `BNEZ MB label` / `HALT`；原子 `FAA MB MB` / `CAS MB MB MB`；同步 `BARRIER`；`NEXT` 废弃（无 CSU）。
- **执行语义改为 PC 序**：emulator 按程序序执行（控制流改 PC），TB 提供读时刻 r=start / 提交时刻 c=start+len 的数据可见性（读前先提交所有 c ≤ r 的延迟写）。
- **已知简化**：循环复用同一绝对 TB（时间不随迭代推进）。零时（len=0）循环即普通串行语义、结果正确；len>0 循环的时间语义待后续精化。

### 9.5 写独占规则修订

- 原「同一提交时刻重叠即冲突」修订为：**同在非零时间块（len>0）且同一提交时刻写重叠才冲突**。
  依据 note3 伪零时假设——len=0 是「串行、写瞬时」，「任意条串行耗时为 0」，重复写是顺序复用而非同时写；
  这也是循环（初始化 + 循环体复用同一地址）合法性的前提。len>0 的并行写重叠才是真正的「同时写冲突」。

### 9.6 @order_auto

- 文件级 `@@order_auto`（可选 `(true|false)`，缺省 false）：声明整个程序的时序可自动推导。
- checker 校验：无控制流/原子/同步指令 + 依赖仅允许 RAW（禁止 in-place / WAW / WAR）。

### 9.7 跨文件时空对齐链接

- `cc link -f PASMfile`：`main=` 主文件 + 若干 `[module f.pasm]` 节，`time_offset` / `addr_offset` 分别给时间与地址偏移；
  对模块整体加 TB 偏移与 MB 地址偏移（符号 MB 不动），合并顶层语句 / 宏 / 标签（重名冲突检测）。
- TB 模型下「时空对齐」从旧模型（note2 矛盾 3）的难题退化为「加偏移 + 拼接」——因为时间已显式，无需 CSU 序列对齐；
  写独占检查在合并后的统一时空上做。
