# 制备记录

overlay_v1是未改动的正确LD.RED母本快照。其manifest的builder SHA对应provenance/prepare_initial.py；初次CPU制备在检查cuobjdump的`-INF ,`空格格式时停止，随后只修正文本断言和已存在文件的逐字节复核。第二次CPU制备在读取O-guard审核器返回值时停止，修正为读取其guards字段；已经生成的native文件须与重新计算字节完全相同才允许继续。最终9个payload全部重新反汇编核验，没有GPU试运行失败被隐藏。

dataflow.py扩展已有审核器的显式操作数语义，补入LEA、标量LDTM/LDS、VOTE.ANY、FMUL2、STS.128和无GPR效果的MEMBAR.ALL.CTA。遇到未知操作语义就失败，没有忽略未知指令。运行门使用最终dataflow.json和脚本哈希。make_runtime.py记录了从既有采集器派生的文件哈希，后续正式采集保持worker不变。
