# link 链接器样例

演示 PASM 链接器（`impl/linker.py`）的独立配置合并流程。

运行：

```console
python impl/linker.py test/link/PASMfile
```

生成 `merged.pasm`（3 个 beat：main 的 init/work + lib1 的 lib_step）。

注意：本样例的 `main.pasm` 最后一个 beat 含 `HALT`，会截断被合并的 `lib1` beat
（串行拼接模型的已知矛盾，见 `notes/note2.md` 的「链接器原型实践」一节）。
