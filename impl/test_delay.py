#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""issue04 delay 指令测试：beat 间起始时间间隔。"""
import sys

sys.path.insert(0, ".")
import pasm

# 1. delay 关联到紧随其后的 beat
m = pasm.load("""
beat A { set SM[0] 1 }
delay 500
beat B { set SM[1] 2 }
delay 1200
beat C { set SM[2] 3 }
""")
m.run()
print("delays =", m.prog.delays)
assert m.prog.delays == [("A", 0), ("B", 500), ("C", 1200)], m.prog.delays

# 2. 十六进制 delay
m = pasm.load("""
beat A { set SM[0] 1 }
delay 0x1000
beat B { set SM[1] 2 }
""")
m.run()
assert m.prog.delays == [("A", 0), ("B", 0x1000)], m.prog.delays

# 3. 执行结果不受 delay 影响
m = pasm.load("""
beat A { set SM[0] 10 }
delay 50
beat B { set SM[1] 20 }
""")
m.run()
assert m.rd_sm(0) == 10 and m.rd_sm(1) == 20

# 4. delta_t 节拍单位校验（只允许 1ps / 1ns / 1us）
for bad in ['delta_t=2.us', 'delta_t=1.ms', 'delta_t=1.5us']:
    try:
        pasm.load(bad + '\nbeat t { set SM[0] 1 }')
        raise AssertionError(f"delta_t 应报错: {bad}")
    except SyntaxError:
        pass
for good in ['delta_t=1.us', 'delta_t=1.ns', 'delta_t=1.ps']:
    pasm.load(good + '\nbeat t { set SM[0] 1 }')

print("delay 测试通过")