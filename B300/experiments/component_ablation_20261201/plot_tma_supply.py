"""Plot measured service slopes; no fabricated cross-warp timeline."""
from pathlib import Path
import json
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
P=Path(__file__).resolve().parent;H=P/'lp_1cta_tma_reuse_unroll_v1'
r=json.loads((H/'SUMMARY.json').read_text());assert r['status']=='PASS_MATCHED_TMA_REUSE'
fig,axes=plt.subplots(1,2,figsize=(12.8,5.5));fig.subplots_adjust(left=.07,right=.98,top=.83,bottom=.27,wspace=.25)
colors=['#315E9F','#278F78','#C36731'];labels=['Resident B','TMA / pool 1','TMA / pool 256'];cases=[(1,0),(1,1),(256,1)]
for ts,ax in enumerate(axes):
    for j,(pool,tma) in enumerate(cases):
        for q,style in [(1,'--'),(2,'-')]:
            ys=[]
            for stage in [1,2,4]:
                c=next(x for x in r['curves'] if (x['ts'],x['grid'],x['stages'],x['pool'],x['tma'],x['reuse'])==(ts,148,stage,pool,tma,q))
                ys.append(c['cycles_per_K128_MMA_group'])
            ax.plot([1,2,4],ys,style,marker='o' if q==1 else 's',color=colors[j],label=f'{labels[j]}, reuse {q}',markersize=4)
            if q==2:ax.annotate(f'{ys[-1]:.0f}',(4,ys[-1]),xytext=(6,4 if j==0 else -13 if j==1 else 3),textcoords='offset points',fontsize=9,color=colors[j])
    ax.set_xticks([1,2,4]);ax.set_xlabel('SMEM stages');ax.set_ylim(0,2200);ax.grid(alpha=.18)
    ax.set_title(('SS: SMEM A + SMEM B' if ts==0 else 'TS: TMEM A + SMEM B'))
    ax.set_ylabel('Fitted cycles / M128 N128 K128 MMA group')
    ax.legend(fontsize=8,loc='upper right')
fig.suptitle('Measured B-tile reuse control | 148 SMs | 190,464 B dynamic SMEM',fontsize=13)
fig.text(.5,.13,'Same code within each path / stage: reuse 2 doubles MMA + SF work, leaves TMA bytes unchanged.\n10 warmups, 2 samples; minimum of per-launch max-CTA clock64; slope over 256 / 1024 / 4096 B stages.',ha='center',fontsize=9)
fig.text(.5,.045,'Standalone operand supply, not full FA. No score/P/O dependencies; slopes cannot be added to predict FA latency.\nResident/TMA convergence shows hiding in this control, not zero TMA latency or a universal SMEM throughput limit.',ha='center',fontsize=9,color='#555555')
(H/'figures').mkdir(exist_ok=True)
for ext in ('png','svg'):fig.savefig(H/'figures'/f'tma_reuse_service.{ext}',dpi=180,bbox_inches='tight')
