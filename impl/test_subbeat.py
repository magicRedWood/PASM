#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""issue03 SubBeat 测试：beat 内 compute/copy/io 三个子块。"""
import sys

sys.path.insert(0, ".")
import pasm


def run(src):
    m = pasm.load(src)
    m.run()
    return m


results = []

# 1. 显式三个子块，跨子块同一地址可多次写（compute 写，copy 再写，不冲突）
m = run("""
beat t {
    compute {
        set SM[0] 5
    }
    copy {
        cp SM[start=0,len=1] SM[start=10,len=1]
    }
}
""")
results.append(("跨子块多次写不冲突", m.rd_sm(10) == 5))

# 2. 同一子块内重复写报错
try:
    pasm.load("""
beat t {
    compute {
        set SM[0] 1
        set SM[0] 2
    }
}
""")
    results.append(("同子块重复写应报错", False))
except RuntimeError:
    results.append(("同子块重复写应报错", True))

# 3. 混合：直接语句归 compute + 显式 copy 子块
m = run("""
beat t {
    set SM[0] 7
    OP[ADD] SM[start=0,len=1] SM[start=0,len=1] SM[start=1,len=1]
    copy {
        cp SM[start=1,len=1] SM[start=2,len=1]
    }
}
""")
results.append(("直接语句归 compute", m.rd_sm(1) == 14 and m.rd_sm(2) == 14))

# 4. @order_auto 跨子块：compute 写、copy 读（阶段间依赖，按子块独立检查，应通过）
m = run("""
@order_auto(true)
beat t {
    compute { set SM[0] 5 }
    copy { cp SM[start=0,len=1] SM[start=10,len=1] }
}
""")
results.append(("order_auto 跨子块", m.rd_sm(10) == 5))

# 5. 同子块内 order_auto WAW 仍报错
try:
    pasm.load("""
@order_auto(true)
beat t {
    compute {
        set SM[0] 1
        set SM[0] 2
    }
}
""")
    results.append(("同子块 order_auto WAW 报错", False))
except RuntimeError:
    results.append(("同子块 order_auto WAW 报错", True))

for name, ok in results:
    print(f"[{'PASS' if ok else 'FAIL'}] {name}")
print()
print(f"总计: {sum(1 for _, ok in results if ok)}/{len(results)} 通过")
sys.exit(0 if all(ok for _, ok in results) else 1)
