"""Plot exact matched results; each dot is a separately captured device sample."""
import json
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
H=Path(__file__).resolve().parent
s=json.loads((H/'summary.json').read_text());rows=s['comparisons'];fig,axs=plt.subplots(1,2,figsize=(13,5.7))
colors=('#455f7a','#cc703b');labels=['170100 / O skip','170100 / O execute','510300 / O skip','510300 / O execute']
for i,r in enumerate(rows):
    for j,(arm,c) in enumerate(zip(('control','score_fmax'),colors)):
        a=r[arm];y=i+(j-.5)*.28
        axs[0].barh(y,a['cycles_per_W'],height=.25,color=c,label=('Full score exp','Score exp → max(x,1)')[j] if i==0 else None)
        axs[0].text(a['cycles_per_W']+20,y,f"{a['cycles_per_W']:.1f}",va='center',fontsize=9)
        axs[1].scatter([100*(v/r['control']['min_ms']-1) for v in a['samples_ms']],[y]*2,color=c,s=25,zorder=3)
        axs[1].plot(100*(a['min_ms']/r['control']['min_ms']-1),y,'|',color=c,markersize=17)
    axs[1].text(.99,i+.37,f"min: {r['control']['min_ms']:.2f} → {r['score_fmax']['min_ms']:.2f} ms",transform=axs[1].get_yaxis_transform(),ha='right',fontsize=8,color='#444444')
for ax in axs:
    ax.set_yticks(range(4),labels);ax.set_ylim(-.55,3.65);ax.invert_yaxis();ax.grid(axis='x',alpha=.2);ax.set_axisbelow(True)
    ax.spines[['top','right']].set_visible(False)
axs[0].set_xlim(0,max(r[a]['cycles_per_W'] for r in rows for a in ('control','score_fmax'))*1.15)
axs[0].set_xlabel('Elapsed SM cycles per logical double-Q / KV step (NCU)')
axs[1].axvline(0,color='#777777',lw=1);axs[1].set_xlabel('Device duration vs matched control minimum (%)')
axs[0].set_title('Fixed-O cycle comparison');axs[1].set_title('All NSYS samples; minimum marked with a bar')
fig.suptitle('LP-FA4 MXFP8 on B300: replace all score EX2, retain other work',fontsize=14,y=.98)
fig.legend(*axs[0].get_legend_handles_labels(),loc='upper center',bbox_to_anchor=(.5,.92),ncol=2,frameon=False)
fig.text(.02,.025,'B=1, H=40, D=128. 10 warmups, 2 NSYS samples per arm. NCU is a separate capture.\nDiagnostic math: exp replaced with max(x,1); not zero-cost deletion or correct attention. Other MMA/TMEM work matched.',fontsize=9)
fig.tight_layout(rect=(0,.1,1,.86));d=H/'figures';d.mkdir(exist_ok=True)
for ext in ('png','svg'):fig.savefig(d/f'full_score_exp_comparison.{ext}',dpi=170)
plt.close(fig)
