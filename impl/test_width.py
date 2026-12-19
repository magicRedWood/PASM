#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""issue01 位宽签名测试：OP 支持可选位宽签名 (w1,w2->wo) / (win->wo)。"""
import sys

sys.path.insert(0, ".")
import pasm


def run(src):
    m = pasm.load(src)
    m.run()
    return m


def check(name, got, want):
    ok = got == want
    print(f"[{'PASS' if ok else 'FAIL'}] {name}: got {got}, want {want}")
    return ok


results = []

# 1. 缺省 DWORD（向后兼容：OP[ADD] 等价 OP[ADD(DWORD,DWORD->DWORD)]）
m = run("""
beat t {
    set SM[0] 200
    set SM[1] 100
    OP[ADD] SM[start=0,len=1] SM[start=1,len=1] SM[start=2,len=1]
    HALT
}
""")
results.append(check("缺省 DWORD 加", m.rd_sm(2), 300))

# 2. 显式 BYTE（8 位回绕）
m = run("""
beat t {
    set SM[0] 200
    set SM[1] 100
    OP[ADD(BYTE,BYTE->BYTE)] SM[start=0,len=1] SM[start=1,len=1] SM[start=2,len=1]
    HALT
}
""")
results.append(check("BYTE 加回绕", m.rd_sm(2), (200 + 100) & 0xFF))

# 3. 显式 WORD（16 位回绕）
m = run("""
beat t {
    set SM[0] 40000
    set SM[1] 30000
    OP[ADD(WORD,WORD->WORD)] SM[start=0,len=1] SM[start=1,len=1] SM[start=2,len=1]
    HALT
}
""")
results.append(check("WORD 加回绕", m.rd_sm(2), (40000 + 30000) & 0xFFFF))

# 4. 一元 NOT(BYTE->BYTE)
m = run("""
beat t {
    set SM[0] 0xF0
    OP[NOT(BYTE->BYTE)] SM[start=0,len=1] SM[start=1,len=1]
    HALT
}
""")
results.append(check("一元 NOT BYTE", m.rd_sm(1), (~0xF0) & 0xFF))

# 5. 浮点显式 F32
m = run("""
beat t {
    set SM[0] 1.5
    set SM[1] 2.5
    OP[FADD(F32,F32->F32)] SM[start=0,len=1] SM[start=1,len=1] SM[start=2,len=1]
    HALT
}
""")
results.append(check("浮点 FADD F32", m.rd_sm(2), 1082130432))  # 4.0f 位模式

# 6. 浮点比较（缺省签名 F32,F32->DWORD，输出整数 0/1）
m = run("""
beat t {
    set SM[0] 1.5
    set SM[1] 2.5
    OP[FLT] SM[start=0,len=1] SM[start=1,len=1] SM[start=2,len=1]
    HALT
}
""")
results.append(check("浮点比较 FLT", m.rd_sm(2), 1))

print()
print(f"总计: {sum(results)}/{len(results)} 通过")
sys.exit(0 if all(results) else 1)
