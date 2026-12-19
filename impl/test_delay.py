#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""issue04 delay 指令测试：beat 间起始时间间隔。"""
import sys

sys.path.insert(0, ".")
import pasm

# 1. delay 关联到紧随其后的 beat
m = pasm.load("""
beat A { set SM[0] 1 }
delay 500 ps
beat B { set SM[1] 2 }
delay 1200 ps
beat C { set SM[2] 3 }
""")
m.run()
print("delays =", m.prog.delays)
assert m.prog.delays == [("A", 0), ("B", 500), ("C", 1200)], m.prog.delays

# 2. 十六进制 delay
m = pasm.load("""
beat A { set SM[0] 1 }
delay 0x1000 ps
beat B { set SM[1] 2 }
""")
m.run()
assert m.prog.delays == [("A", 0), ("B", 0x1000)], m.prog.delays

# 3. 执行结果不受 delay 影响
m = pasm.load("""
beat A { set SM[0] 10 }
delay 50 ps
beat B { set SM[1] 20 }
""")
m.run()
assert m.rd_sm(0) == 10 and m.rd_sm(1) == 20

print("delay 测试通过")
