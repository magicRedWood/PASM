# -*- coding: utf-8 -*-
"""MLIRPASM dialect 的验证脚本：解析 PASM 文本 → IR → 检查器。"""
import sys

sys.path.insert(0, ".")

from parser import parse
from checker import verify
from ir import print_ir


def check(src, should_pass, desc):
    try:
        module = parse(src)
        errors = verify(module)
        ok = len(errors) == 0
        err = errors[0] if errors else ""
    except Exception as e:
        ok = False
        err = str(e)
    status = "PASS" if ok == should_pass else "FAIL"
    print(f"[{status}] {desc}")
    if ok != should_pass:
        print(f"   期望 {'通过' if should_pass else '报错'}, 实际 {'通过' if ok else '报错'}")
        if err:
            print(f"   错误: {err}")
    return ok == should_pass


results = []

# 合法：不同地址纯写（order_auto）
results.append(check("""
@order_auto(true)
beat setup {
    set SM[0] 1
    set SM[1] 2
    set SM[3] 3
    set SM[4] 4
}
""", True, "合法：不同地址纯写"))

# 合法：RAW 依次写入链（order_auto）
results.append(check("""
@order_auto(true)
beat chain {
    set SM[0] 5
    CPU[0].OP[ADD] SM[start=0,len=1] SM[start=1,len=1] SM[start=2,len=1]
    cp SM[start=2,len=1] SM[start=10,len=1]
}
""", True, "合法：RAW 依次写入链"))

# 非法：循环写入（交换，触发 WAR）
results.append(check("""
@order_auto(true)
beat swap {
    CPU[0].OP[ADD] SM[start=0,len=1] SM[start=1,len=1] SM[start=2,len=1]
    CPU[0].OP[ADD] SM[start=2,len=1] SM[start=1,len=1] SM[start=0,len=1]
}
""", False, "非法：循环写入（交换）"))

# 非法：写写冲突 WAW
results.append(check("""
@order_auto(true)
beat bad_waw {
    set SM[0] 1
    set SM[0] 2
}
""", False, "非法：写写冲突 WAW"))

# 非法：in-place
results.append(check("""
@order_auto(true)
beat bad_inplace {
    cp SM[start=0,len=2] SM[start=0,len=2]
}
""", False, "非法：in-place"))

# 非法：控制流
results.append(check("""
@order_auto(true)
beat bad_flow {
    set SM[0] 1
    HALT
}
""", False, "非法：控制流 HALT"))

# 写独占：同 beat 写 SM 重叠（无 order_auto 也检查）
results.append(check("""
beat wconflict {
    set SM[0] 1
    set SM[0] 2
}
""", False, "写独占：同 beat 写 SM 重叠"))

# 块纯度：硬编码 SM 地址
results.append(check("""
@block bad(in a, out b) {
    set SM[100] 1
}
beat { }
""", False, "块纯度：硬编码 SM 地址"))

# 块纯度：写非 out 参数
results.append(check("""
@block bad(in a) {
    cp SM[start=0,len=1] SM[start=a,len=1]
}
beat { }
""", False, "块纯度：写非 out 参数"))

# 合法：块定义正确（in/out 方向正确，走参数）
results.append(check("""
@block add_step(in a, in b, out c) {
    CPU[0].OP[ADD] SM[start=a,len=1] SM[start=b,len=1] SM[start=c,len=1]
}
beat { }
""", True, "合法：块定义正确"))

# 无标注 beat：不检查 order_auto（有依赖也放行，但写独占仍检查）
results.append(check("""
beat normal {
    set SM[0] 1
    cp SM[start=0,len=1] SM[start=10,len=1]
}
""", True, "无标注：不检查 order_auto"))

print()
print(f"总计: {sum(results)}/{len(results)} 通过")
sys.exit(0 if all(results) else 1)
