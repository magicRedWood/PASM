#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""@task_tick_count 服务契约测试：CSU 完成服务的时间（task_period）。"""
import sys

sys.path.insert(0, ".")
import pasm


# 1. @task_tick_count(N) 标注在 CSU 上，解析为 task_tick_count 字段
m = pasm.load("""
@task_tick_count(100)
csu A { set SM[0] 1 }
""")
m.run()
c = m.prog.csus[0]
print("task_tick_count =", c.task_tick_count)
print("task_period =", c.task_period())
assert c.task_tick_count == 100, c.task_tick_count
assert c.task_period() == 100, c.task_period()

# 2. 未标注的 CSU：task_tick_count 为 None，task_period 缺省 1 个时隙
m = pasm.load("""
csu B { set SM[1] 2 }
""")
m.run()
c = m.prog.csus[0]
print("unannotated task_period =", c.task_period())
assert c.task_tick_count is None
assert c.task_period() == 1, c.task_period()

# 3. 十六进制参数
m = pasm.load("""
@task_tick_count(0x1000)
csu C { set SM[2] 3 }
""")
m.run()
assert m.prog.csus[0].task_tick_count == 0x1000

# 4. 执行结果不受 task_tick_count 影响（服务周期是时间契约，不改变数据流语义）
m = pasm.load("""
@task_tick_count(50)
csu A { set SM[0] 10 }
csu B { set SM[1] 20 }
""")
m.run()
assert m.rd_sm(0) == 10 and m.rd_sm(1) == 20

# 5. 一个时隙 = 一个基准时钟节拍 = 1ps（服务契约的时间粒度常量）
print("SLOT_PS =", pasm.SLOT_PS)
assert pasm.SLOT_PS == 1

# 6. 后置标注 @start_at_offset(M)：CSU 起始时间偏移
m = pasm.load("""
csu A { set SM[0] 1 } @start_at_offset(100)
csu B { set SM[1] 2 } @start_at_offset(250)
""")
m.run()
c = m.prog.csus[0]
print("start_at_offset =", c.start_at_offset)
print("start_offset =", c.start_offset())
assert c.start_at_offset == 100, c.start_at_offset
assert c.start_offset() == 100
assert m.prog.csus[1].start_at_offset == 250

# 7. 未标注后置偏移：缺省 0
m = pasm.load("""
csu C { set SM[2] 3 }
""")
m.run()
c = m.prog.csus[0]
assert c.start_at_offset is None
assert c.start_offset() == 0, c.start_offset()

# 8. 前置 + 后置标注可同时存在
m = pasm.load("""
@task_tick_count(100)
csu D { set SM[3] 4 } @start_at_offset(50)
""")
m.run()
c = m.prog.csus[0]
assert c.task_tick_count == 100
assert c.start_at_offset == 50
assert c.task_period() == 100 and c.start_offset() == 50

print("task_tick_count / start_at_offset 测试通过")
