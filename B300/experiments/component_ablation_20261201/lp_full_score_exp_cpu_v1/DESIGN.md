# 完整score exp独立替换

目标是在最新LD.RED版本中替换全部score exp，保留原row_max、score scale/subtract、row_sum、P转换、O rescale的exp、同步与数据搬运。此前exp68二进制NOP只处理了不带显式scoreboard的68条，不能代表整个exp链。

本实验只改SoftmaxSm100.apply_exp2_convert中硬件exp路径的两个循环调用位置，使用带真实输入依赖的volatile max(x,1)。掩码-inf被映射到1，所有分母保持正；这刻意改变softmax数学，仅用于诊断，不能称为正确FA或纯删除零成本。row_max本身保持原LD.RED算法；替换操作的FMNMX数量必须与去掉的score MUFU.EX2数量对应。

源级编译让编译器重新生成合法依赖/scoreboard，不手工NOP掉仍有完成等待的EX2。随后检查所有非目标算术、MMA、TMA、score读、P写、转换和同步数量；如果重编译改变了它们，必须报告并调整，不能默认等价。

完整O策略用每个新cubin中经结构审计的两处guard谓词精确修改，实现固定全跳过/全执行；除两个字节外保持该母本完全相同。两种O策略分别比较control与score_fmax，双shape170100/510300、H40、D128。每批预热10次、正式2次，取主kernel设备时长最优值；保留全部样本及同次NCU频率/动态工作量。完整FP32质量门仅用于原生正确控制，诊断需有限、重复稳定及AOT往返一致。

先做非对齐小shape的源编译与输出检查，再审计实际二进制；大shape必须重新编译、验证完整cubin与其适用gate匹配。对结果不预设加速，不能把单项收益相加。
