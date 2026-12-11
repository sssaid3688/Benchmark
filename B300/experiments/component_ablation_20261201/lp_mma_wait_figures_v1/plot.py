"""Plot verified counters and a SASS-derived ordering schematic, not a timeline."""
import hashlib
import json
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch,FancyArrowPatch
H=Path(__file__).resolve().parent;P=H.parent
source=P/'lp_mma_wait_cpu_v1/SUMMARY.json';s=json.loads(source.read_text())
assert s['status']=='PASS_REVIEWED_MMA_WAIT_EVIDENCE'
plt.rcParams.update({'font.family':'Microsoft YaHei','axes.unicode_minus':False,'svg.fonttype':'none','font.size':11})
colors=['#254562','#118577'];arms=['control','defer_qk0_wait'];labels=['原等待位置','QK0 等待后移']
fig,axes=plt.subplots(1,2,figsize=(12,5.5))
for ax,key,title,lim,unit in [(axes[0],'cycles_per_W','归一 elapsed 周期',(0,1800),'cycles / 双Q-KV逻辑步'),(axes[1],'TC_percent','Tensor Core 活跃比例',(0,100),'%')]:
    for j,arm in enumerate(arms):
        values=[r[key][arm] for r in s['comparisons']]
        xs=[i+(j-.5)*.3 for i in range(2)]
        ax.bar(xs,values,width=.27,color=colors[j],label=labels[j])
        for x,y in zip(xs,values):ax.text(x,y+lim[1]*.018,f'{y:.2f}',ha='center',fontsize=10)
    ax.set_xticks([0,1],['(1,40,170100,128)','(1,40,510300,128)']);ax.set_ylim(*lim)
    ax.set_title(title,pad=16,fontweight='bold');ax.set_ylabel(unit)
    ax.grid(axis='y',alpha=.15);ax.set_axisbelow(True);ax.spines[['top','right']].set_visible(False)
handles,legend_labels=axes[0].get_legend_handles_labels()
fig.legend(handles,legend_labels,loc='upper center',bbox_to_anchor=(.5,.895),ncol=2,frameon=False)
fig.suptitle('QK0 等待后移：MMA 工作量不变，周期减少约 12.4%',fontsize=16,fontweight='bold',y=.98)
fig.text(.05,.045,'constant-P + local scale=1 + O全跳过诊断版，非正确FA性能。每臂一次普通NCU捕获；全部四批监测通过。\nTC活跃比例不是整卡标称峰值利用率；周期归一为平均SM elapsed cycles × 148 / W。',fontsize=9,color='#475569')
fig.tight_layout(rect=[0,.13,1,.91]);fig.savefig(H/'cycles_and_tc.png',dpi=180);fig.savefig(H/'cycles_and_tc.svg');plt.close(fig)

fig,ax=plt.subplots(figsize=(12,5));ax.set_xlim(0,12);ax.set_ylim(0,5);ax.axis('off')
rows=[['PV0','QK0','等 QK0','PV1','QK1','等 QK1'],['PV0','QK0','PV1','等 QK0','QK1','等 QK1']]
for i,row in enumerate(rows):
    y=3.35-i*1.55
    ax.text(.15,y+.65,labels[i],fontweight='bold',fontsize=12,color=colors[i])
    for j,label in enumerate(row):
        x=.25+j*1.95
        col='#f4bc67' if label.startswith('等') else ('#8fccc5' if label=='PV1' else '#dce6f0')
        ax.add_patch(FancyBboxPatch((x,y),1.6,.55,boxstyle='round,pad=0.06',facecolor=col,edgecolor='none'))
        ax.text(x+.8,y+.275,label,ha='center',va='center',fontsize=11)
        if j<5:ax.add_patch(FancyArrowPatch((x+1.68,y+.275),(x+1.94,y+.275),arrowstyle='-|>',mutation_scale=12,color='#62748b'))
ax.text(.25,.95,'两个完成等待、全部 named 通知、MMA / scale copy / TMA / P 写入均保留。',fontsize=11)
ax.text(.25,.45,'这是经 SASS 核对的程序顺序示意；方框等宽，不表示实测耗时或异步 MMA 的真实执行区间。',fontsize=10,color='#475569')
fig.suptitle('改变的是完成等待的位置，让独立 PV1 更早提交',fontsize=15,fontweight='bold',y=.98)
fig.tight_layout(rect=[0,0,1,.92]);fig.savefig(H/'verified_program_order.png',dpi=180);fig.savefig(H/'verified_program_order.svg');plt.close(fig)
manifest=dict(summary_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),plot_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),files={f.name:hashlib.sha256(f.read_bytes()).hexdigest() for f in H.iterdir() if f.suffix in ('.png','.svg')},caveat='Ordering schematic is not measured timing.')
(H/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n');print(json.dumps(manifest,indent=2))
