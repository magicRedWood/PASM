# -*- coding: utf-8 -*-
"""参考解释器的验证脚本：执行 IR，断言 SM 结果与原始语义一致。"""
import sys

sys.path.insert(0, ".")

from interpreter import run_src


def run_expect(src, expected, desc):
    """执行 src，检查 SM[addr] == val（expected 为 {addr: val} 字典）。"""
    try:
        interp = run_src(src)
        ok = True
        err = ""
        for addr, val in expected.items():
            got = interp.rd_sm(addr)
            if got != val:
                ok = False
                err = f"SM[{addr}] 期望 {val}，实际 {got}"
                break
    except Exception as e:
        ok = False
        err = str(e)
    status = "PASS" if ok else "FAIL"
    print(f"[{status}] {desc}")
    if not ok:
        print(f"   错误: {err}")
    return ok


results = []

# 简单计算：5 + 3 = 8
results.append(run_expect("""
beat main {
    set SM[0] 5
    set SM[1] 3
    CPU[0].OP[ADD] SM[start=0,len=1] SM[start=1,len=1] SM[start=10,len=1]
}
""", {10: 8}, "简单计算 5+3=8"))

# 归约：1+2+3+4 = 10
results.append(run_expect("""
beat main {
    set SM[0] 1
    set SM[1] 2
    set SM[2] 3
    set SM[3] 4
    CPU[0].REDUCE.OP[SUM(DWORD->DWORD),count=4] SM[start=0,len=4] SM[start=100,len=1]
}
""", {100: 10}, "归约 SUM=10"))

# 控制流：BNEZ 跳转，跳过 SM[1]
results.append(run_expect("""
beat main {
    set SM[0] 1
    BNEZ SM[start=0,len=1] done
    set SM[1] 99
done:
    set SM[2] 5
}
""", {1: 0, 2: 5}, "控制流 BNEZ 跳转"))

# 块调用：@add(5, 3, 10) → SM[10] = 8
results.append(run_expect("""
@block add(in a, in b, out c) {
    CPU[0].OP[ADD] SM[start=a,len=1] SM[start=b,len=1] SM[start=c,len=1]
}
beat main {
    set SM[5] 5
    set SM[3] 3
    @add(5, 3, 10)
}
""", {10: 8}, "块调用 @add(5,3,10)=8"))

# self 数据并行：SM[100..103] 加倍 → SM[200..203]
results.append(run_expect("""
@@cores(4)
beat main {
    set SM[100] 1
    set SM[101] 2
    set SM[102] 3
    set SM[103] 4
    CPU[self].OP[ADD] SM[start=100+self,len=1] SM[start=100+self,len=1] SM[start=200+self,len=1]
}
""", {200: 2, 201: 4, 202: 6, 203: 8}, "self 数据并行（加倍）"))

# 浮点：1.5 + 2.5 = 4.0
results.append(run_expect("""
beat main {
    set SM[0] 1.5
    set SM[1] 2.5
    CPU[0].OP[FADD] SM[start=0,len=1] SM[start=1,len=1] SM[start=10,len=1]
}
""", {10: 0x40800000}, "浮点 FADD 1.5+2.5=4.0"))

print()
print(f"总计: {sum(results)}/{len(results)} 通过")
sys.exit(0 if all(results) else 1)
