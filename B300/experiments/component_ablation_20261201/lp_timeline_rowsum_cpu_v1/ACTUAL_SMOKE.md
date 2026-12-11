# 独立 row_sum probe smoke 实际结果

主任务已在B300实际执行H40 S8193四臂smoke，`smoke_v1/worker/result.json`为`PASS_INDEPENDENT_ROWSUM_PROBE_SMOKE`。本子任务随后只读下载并核对；完整smoke文件位于本地同目录。

| variant | sum模式 | finite | 重复逐位一致 | 与原始输出逐位一致 |
|---|---|---|---|---|
| off | keep | PASS | PASS | 是 |
| probe | keep | PASS | PASS | 是 |
| off | freeze | PASS | PASS | 否，诊断预期 |
| probe | freeze | PASS | PASS | 否，诊断预期 |

keep和freeze各自的off/probe输出均逐位相同；四臂probe结构验证均通过，keep通过参考门。freeze故意改变最终归一化，PASS仅指诊断有限性、重复性、ABI/payload加载和探针门，不能称正确FA。

gate文件SHA256：`aa6ce91191a5f5c6083d7c9bfa53a958cde6ee229d29ee1dc95813a0cd6fdaa0`。该结果尚不代替H40 S170100/510300正式probe capture、监控与局部R/W/T比较。
