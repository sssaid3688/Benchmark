"""Compare the same wait-placement change in diagnostic and complete FA."""
import hashlib
import json
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
H=Path(__file__).resolve().parent;P=H.parent
paths=[P/'lp_mma_wait_cpu_v1/SUMMARY.json',P/'lp_native_wait_cpu_v1/SUMMARY.json']
data=[json.loads(p.read_text()) for p in paths]
assert [s['status'] for s in data]==['PASS_REVIEWED_MMA_WAIT_EVIDENCE','PASS_REVIEWED_NATIVE_WAIT_EVIDENCE']
plt.rcParams.update({'font.family':'Microsoft YaHei','axes.unicode_minus':False,'svg.fonttype':'none','font.size':12})
fig,ax=plt.subplots(figsize=(10,5.8));colors=['#254562','#16877d']
for i,q in enumerate((170100,510300)):
    values=[next(r['elapsed_cycle_reduction_percent'] for r in s['comparisons'] if r['sequence']==q) for s in data]
    xs=[j+(i-.5)*.3 for j in range(2)]
    ax.bar(xs,values,width=.27,color=colors[i],label=f'(1,40,{q},128)')
    for x,y in zip(xs,values):ax.text(x,y+(.35 if y>=0 else -.45),f'{y:+.2f}%',ha='center',va='bottom' if y>=0 else 'top',fontweight='bold')
ax.axhline(0,color='#526477',linewidth=.9);ax.set_ylim(-4.5,15)
ax.set_xticks([0,1],['constant-P / O全跳过诊断','完整 softmax / 原生 O correction'])
ax.set_ylabel('elapsed 周期减少比例（正值为改善）')
ax.set_title('同一处等待后移：诊断版受益，完整 FA 未受益',fontsize=17,fontweight='bold',pad=18)
ax.legend(frameon=False,loc='upper right');ax.grid(axis='y',alpha=.15);ax.set_axisbelow(True);ax.spines[['top','right']].set_visible(False)
fig.text(.06,.05,'各对照实际MMA及TMEM读写量相同；完整FA两臂输出逐位一致。\n每臂一次普通NCU捕获，非统计置信区间。重编译仍会改变寄存器分配和排程。',fontsize=10,color='#475569')
fig.tight_layout(rect=[0,.15,1,1]);fig.savefig(H/'diagnostic_vs_native_cycles.png',dpi=180);fig.savefig(H/'diagnostic_vs_native_cycles.svg');plt.close(fig)
m=dict(sources={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in paths},plot_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),files={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in H.iterdir() if p.suffix in ('.png','.svg')})
(H/'manifest.json').write_text(json.dumps(m,indent=2)+'\n');print(json.dumps(m,indent=2))
