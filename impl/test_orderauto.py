#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""@order_auto 检查器的验证脚本：合法用例应通过，非法用例应报错。"""
import sys

sys.path.insert(0, ".")
import pasm


def check(src, should_pass, desc):
    try:
        pasm.load(src)
        ok = True
        err = ""
    except Exception as e:
        ok = False
        err = str(e)
    status = "PASS" if ok == should_pass else "FAIL"
    print(f"[{status}] {desc}")
    if ok != should_pass:
        print(f"   期望 {'通过' if should_pass else '报错'}, 实际 {'通过' if ok else '报错'}")
        if err:
            print(f"   错误: {err.splitlines()[0] if err else ''}")
    return ok == should_pass


results = []

# 合法：不同地址的纯写（完全独立）
results.append(check("""
@order_auto(true)
beat setup {
    set SM[0] 1
    set SM[1] 2
    set SM[3] 3
    set SM[4] 4
}
""", True, "合法：不同地址纯写"))

# 合法：RAW 依次写入链（set -> OP -> cp）
results.append(check("""
@order_auto(true)
beat chain {
    set SM[0] 5
    OP[ADD] SM[start=0,len=1] SM[start=1,len=1] SM[start=2,len=1]
    cp SM[start=2,len=1] SM[start=10,len=1]
}
""", True, "合法：RAW 依次写入链"))

# 合法：self 数据并行，各核写各自独立 SM 地址
results.append(check("""
@@cores(4)
@order_auto(true)
beat fill {
    cp SM[start=100+self,len=1] SM[start=200+self,len=1]
}
""", True, "合法：self 数据并行独立写入"))

# 非法：交换（循环写入，触发 WAR）
results.append(check("""
@order_auto(true)
beat swap {
    OP[ADD] SM[start=0,len=1] SM[start=1,len=1] SM[start=2,len=1]
    OP[ADD] SM[start=2,len=1] SM[start=1,len=1] SM[start=0,len=1]
}
""", False, "非法：循环写入（交换）"))

# 非法：写写冲突（WAW）
results.append(check("""
@order_auto(true)
beat bad_waw {
    set SM[0] 1
    set SM[0] 2
}
""", False, "非法：写写冲突 WAW"))

# 非法：读后写（WAR）
results.append(check("""
@order_auto(true)
beat bad_war {
    cp SM[start=0,len=1] SM[start=5,len=1]
    set SM[0] 9
}
""", False, "非法：读后写 WAR"))

# 非法：in-place（cp 源与目标重叠）
results.append(check("""
@order_auto(true)
beat bad_inplace {
    cp SM[start=0,len=2] SM[start=0,len=2]
}
""", False, "非法：in-place"))

# 非法：控制流 HALT
results.append(check("""
@order_auto(true)
beat bad_flow {
    set SM[0] 1
    HALT
}
""", False, "非法：控制流 HALT"))

# 非法：BARRIER
results.append(check("""
@order_auto(true)
beat bad_barrier {
    set SM[0] 1
    BARRIER
}
""", False, "非法：BARRIER"))

# 无标注：不检查（有依赖也放行）
results.append(check("""
beat normal {
    set SM[0] 1
    cp SM[start=0,len=1] SM[start=10,len=1]
}
""", True, "无标注：不检查"))

# @order_auto(false)：显式关闭，不检查
results.append(check("""
@order_auto(false)
beat off {
    set SM[0] 1
    cp SM[start=0,len=1] SM[start=10,len=1]
}
""", True, "order_auto(false)：不检查"))

print()
print(f"总计: {sum(results)}/{len(results)} 通过")
sys.exit(0 if all(results) else 1)
