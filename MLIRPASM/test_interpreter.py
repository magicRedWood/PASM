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
csu main {
    set SM[0] 5
    set SM[1] 3
    OP[ADD] SM[start=0,len=1] SM[start=1,len=1] SM[start=10,len=1]
}
""", {10: 8}, "简单计算 5+3=8"))

# 归约：1+2+3+4 = 10
results.append(run_expect("""
csu main {
    set SM[0] 1
    set SM[1] 2
    set SM[2] 3
    set SM[3] 4
    REDUCE.OP[SUM(DWORD->DWORD),count=4] SM[start=0,len=4] SM[start=100,len=1]
}
""", {100: 10}, "归约 SUM=10"))

# 控制流：BNEZ 跳转，跳过 SM[1]
results.append(run_expect("""
csu main {
    set SM[0] 1
    BNEZ SM[start=0,len=1] done
    set SM[1] 99
done:
    set SM[2] 5
}
""", {1: 0, 2: 5}, "控制流 BNEZ 跳转"))

# 宏调用：@add(5, 3, 10) → SM[10] = 8
results.append(run_expect("""
@macro add(in a, in b, out c) {
    OP[ADD] SM[start=a,len=1] SM[start=b,len=1] SM[start=c,len=1]
}
csu main {
    set SM[5] 5
    set SM[3] 3
    @add(5, 3, 10)
}
""", {10: 8}, "宏调用 @add(5,3,10)=8"))

# self 数据并行：SM[100..103] 加倍 → SM[200..203]
results.append(run_expect("""
@@cores(4)
csu main {
    set SM[100] 1
    set SM[101] 2
    set SM[102] 3
    set SM[103] 4
    OP[ADD] SM[start=100+self,len=1] SM[start=100+self,len=1] SM[start=200+self,len=1]
}
""", {200: 2, 201: 4, 202: 6, 203: 8}, "self 数据并行（加倍）"))

# 浮点：1.5 + 2.5 = 4.0
results.append(run_expect("""
csu main {
    set SM[0] 1.5
    set SM[1] 2.5
    OP[FADD] SM[start=0,len=1] SM[start=1,len=1] SM[start=10,len=1]
}
""", {10: 0x40800000}, "浮点 FADD 1.5+2.5=4.0"))

# 子块执行顺序：compute → copy → io
results.append(run_expect("""
csu main {
    compute { set SM[0] 5 }
    copy { cp SM[start=0,len=1] SM[start=10,len=1] }
    io { set SM[20] 7 }
}
""", {0: 5, 10: 5, 20: 7}, "子块执行顺序 compute→copy→io"))

# @private 宏：私有区分配独立地址，不冲突
results.append(run_expect("""
@macro add_scale(in a, in b, out c) {
    @private tmp = 1
    OP[ADD] SM[start=a,len=1] SM[start=b,len=1] SM[start=tmp,len=1]
    cp SM[start=tmp,len=1] SM[start=c,len=1]
}
csu main {
    set SM[5] 3
    set SM[6] 4
    @add_scale(5, 6, 100)
}
""", {100: 7}, "@private 宏 add_scale"))

# 位宽签名：200 + 100 按 BYTE 回绕 = 44
results.append(run_expect("""
csu main {
    set SM[0] 200
    set SM[1] 100
    OP[ADD(BYTE,BYTE->BYTE)] SM[start=0,len=1] SM[start=1,len=1] SM[start=10,len=1]
}
""", {10: 44}, "位宽签名 BYTE 加回绕"))

# in/out 声明：纯接口，不改变执行语义
results.append(run_expect("""
csu main {
    in { SM[start=0,len=1] }
    out { SM[start=10,len=1] }
    set SM[0] 5
    cp SM[start=0,len=1] SM[start=10,len=1]
}
""", {10: 5}, "in/out 声明（声明性）"))

print()
print(f"总计: {sum(results)}/{len(results)} 通过")
sys.exit(0 if all(results) else 1)
