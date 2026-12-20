#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""issue06 分析工具测试：空间 / 计算 / 交换复杂度、紧致性、最短 CSU 周期。"""
import sys

sys.path.insert(0, ".")
import pasm


def load(src):
    m = pasm.load(src)
    m.run()
    return m.prog


# 1. 空间 / 计算 / 交换复杂度
prog = load("""
csu matmul {
    set SM[0] 1
    set SM[1] 2
    set SM[10] 5
    cp SM[start=10,len=1] SM[start=30,len=1]
    PARALLEL.OP[MUL(BYTE,BYTE->WORD),count=2] SM[start=0,len=2] SM[start=30,len=2] SM[start=40,len=2]
    REDUCE.OP[SUM(WORD->WORD),count=2] SM[start=40,len=2] SM[start=20,len=1]
    HALT
}
""")
c = pasm.analyze_complexity(prog)
print("complexity =", c)
# space: 最大地址 = 40 + 2 = 42
assert c["space"] == 42, c["space"]
# compute: PARALLEL + REDUCE = 2
assert c["compute"] == 2, c["compute"]
# exchange: cp = 1
assert c["exchange"] == 1, c["exchange"]

# 2. 紧致性：实际占用字数 / 地址跨度
prog = load("""
csu t {
    set SM[0] 1
    set SM[9] 2
}
""")
comp = pasm.analyze_compactness(prog)
print("compactness =", comp)
# 占用 {0, 9} 2 个字，跨度 10
assert abs(comp - 0.2) < 1e-9, comp

# 3. 最短 CSU 周期
prog = load("""
@task_tick_count(100)
csu A { set SM[0] 1 }
@task_tick_count(50)
csu B { set SM[1] 2 }
""")
mp = pasm.min_csu_period(prog)
print("min_period =", mp)
assert mp == 50, mp

# 4. 空程序 / 单 CSU 缺省周期
prog = load("""
csu A { set SM[0] 1 }
""")
assert pasm.min_csu_period(prog) == 1

# 5. 自包含：self 数据并行 + 宏展开后的复杂度
prog = load("""
@@cores(4)
csu fill {
    cp SM[start=100+self,len=1] SM[start=200+self,len=1]
}
""")
c = pasm.analyze_complexity(prog)
print("self complexity =", c)
# self 展开为 4 份 cp，交换复杂度 4
assert c["exchange"] == 4, c["exchange"]

print("issue06 分析工具测试通过")
