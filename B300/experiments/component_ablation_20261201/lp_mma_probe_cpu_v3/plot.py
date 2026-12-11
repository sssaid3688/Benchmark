"""Figures from accepted last-launch timestamps; requires completed SUMMARY.json."""
import hashlib
import json
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

H=Path(__file__).resolve().parent
data=json.loads((H/'SUMMARY.json').read_text(encoding='utf-8'))
assert data['status']=='PASS_BOTH_SHAPES_ALL_FOUR_PARENTS_MATCHED_PROBE_EVIDENCE'
groups={(g['sequence'],g['arm']):g for g in data['groups']}
arms=['native_control','native_defer_qk0_wait','diagnostic_control','diagnostic_defer_qk0_wait']
labels=['Native\noriginal wait','Native\nshifted wait','Constant-P\noriginal wait','Constant-P\nshifted wait']
colors=['#426fa8','#df8b45','#65a98b','#ae83c1','#ba6573','#a4a9af']
legend=['A–B: original QK0 wait','B–C: P1/O1 ready wait','C–D: PV1 + deferred wait',
        'D–E: p0 notification','E–F: QK1 + completion wait','F–next A: PV0/QK0 side']
plt.rcParams.update({'font.family':'DejaVu Sans','font.size':10,'axes.spines.top':False,'axes.spines.right':False})
out=H/'figures';out.mkdir(exist_ok=True)
fig,axs=plt.subplots(2,2,figsize=(15,10))
for row,q in enumerate((170100,510300)):
    for col,w in enumerate(('early','late')):
        ax=axs[row,col];values=np.array([groups[(q,a)]['mean_windows'][w]['mean_spans_ns'] for a in arms]);bottom=np.zeros(4)
        for k in range(6):
            ax.bar(range(4),values[:,k],bottom=bottom,color=colors[k],label=legend[k],width=.65)
            bottom+=values[:,k]
        for i,a in enumerate(arms):
            actual=[p['windows'][col]['mean_full_step_ns'] for p in groups[(q,a)]['probes']]
            ax.plot([i-.10,i+.10],actual,'k.',markersize=5)
            ax.text(i,bottom[i]+max(bottom)*.025,f'{bottom[i]:.0f}',ha='center',fontsize=10)
        ax.set_ylim(0,max(bottom)*1.17);ax.set_xticks(range(4),labels);ax.set_ylabel('MMA-lane program span (ns per full loop step)')
        ax.set_title(f'(1,40,{q},128) · {w} window',fontweight='bold');ax.grid(axis='y',alpha=.15);ax.set_axisbelow(True)
fig.suptitle('Where does the moved QK0 wait go?',fontsize=19,fontweight='bold',y=.99)
handles,labs=axs[0,0].get_legend_handles_labels();fig.legend(handles,labs,ncol=3,loc='lower center',bbox_to_anchor=(.5,.035),frameon=False)
fig.text(.5,.014,'Bars: mean of 7 adjacent steps × 2 captures, CTA0 first work tile, warp12 lane0. Dots: each capture mean. No confidence intervals.\nProgram spans include instrumentation; they are not Tensor Core execution times or whole-GPU component shares.',ha='center',fontsize=9,color='#444')
fig.tight_layout(rect=(0,.12,1,.955))
for ext in ('png','svg'):fig.savefig(out/f'wait_transfer_measured.{ext}',dpi=180)
plt.close(fig)

for q in (170100,510300):
    fig,axs=plt.subplots(2,1,figsize=(16,9))
    for wi,w in enumerate(('early','late')):
        ax=axs[wi];maxend=0
        for ai,arm in enumerate(arms):
            sample=groups[(q,arm)]['probes'][0]['windows'][wi];ts=sample['timestamps_ns'];base=ts[0][0]
            for step in range(3):
                points=ts[step]+[ts[step+1][0]]
                for k in range(6):
                    lo,hi=points[k]-base,points[k+1]-base
                    ax.barh(3-ai,hi-lo,left=lo,height=.62,color=colors[k],edgecolor='white',linewidth=.5)
                    if hi-lo>95:ax.text((hi+lo)/2,3-ai,['AB','BC','CD','DE','EF','FA'][k],ha='center',va='center',fontsize=8,color='white' if k in (0,3,4) else '#222')
                ax.text(ts[step][0]-base,3-ai+.35,f'j={sample["j_range"][0]+step}',fontsize=8,va='bottom')
                maxend=max(maxend,ts[step+1][0]-base)
        ax.set_xlim(0,maxend*1.025);ax.set_yticks([3,2,1,0],[x.replace('\n',' / ') for x in labels]);ax.set_xlabel('ns since this row’s own first A timestamp')
        ax.set_title(f'{w.title()} window · first three complete steps of probe capture 1',loc='left',fontweight='bold')
        ax.set_ylim(-.55,3.75);ax.grid(axis='x',alpha=.15);ax.set_axisbelow(True)
    fig.suptitle(f'Measured MMA-warp program timeline · (1,40,{q},128)',fontsize=18,fontweight='bold',y=.99)
    patches=[plt.Rectangle((0,0),1,1,color=c) for c in colors]
    fig.legend(patches,legend,ncol=3,loc='lower center',bbox_to_anchor=(.5,.035),frameon=False)
    fig.text(.5,.012,'Each row is a different launch and starts at its own A=0. This is not a simultaneous cross-warp overlap chart.\nSix actual globaltimer boundaries; data belong to the last of two captured launches, not necessarily the fastest launch.',ha='center',fontsize=9,color='#444')
    fig.tight_layout(rect=(0,.14,1,.955))
    for ext in ('png','svg'):fig.savefig(out/f'mma_timeline_{q}.{ext}',dpi=180)
    plt.close(fig)

manifest={'summary_sha256':hashlib.sha256((H/'SUMMARY.json').read_bytes()).hexdigest(),
          'plot_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
          'files':{f.name:hashlib.sha256(f.read_bytes()).hexdigest() for f in out.iterdir() if f.suffix in ('.png','.svg')}}
(out/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n',encoding='utf-8')
print(json.dumps(manifest))
