"""Plot both shapes, main-kernel samples and independent cycle measurements."""
from pathlib import Path
import json
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np
P=Path(__file__).resolve().parent;H=P/'lp_score_register_common_v1'
d=json.loads((H/'SUMMARY.json').read_text());assert d['status']=='PASS_COMMON_SCORE_LOAD_MATCHED_RESULTS'
p=d['pairs'];x=np.arange(4);w=.33
fig,axes=plt.subplots(1,2,figsize=(12.8,5.8));fig.subplots_adjust(left=.07,right=.98,top=.82,bottom=.28,wspace=.30)
ax=axes[0]
for key,offset,color,label in [('before',-w/2,'#3d6ba8','Reload scores'),('after',w/2,'#d58135','Retain scores')]:
    ys=[v[key]['cycles_per_W'] for v in p]
    bars=ax.bar(x+offset,ys,w,color=color,label=label)
    ax.bar_label(bars,labels=[f'{y:.0f}' for y in ys],padding=3,fontsize=9)
ax.set_ylabel('Elapsed SM cycles / logical W step');ax.set_ylim(0,2500)
ax.set_title('Independent NCU capture');ax.legend(fontsize=9);ax.grid(axis='y',alpha=.16)
labels=['170100\nO skip','170100\nO execute','510300\nO skip','510300\nO execute']
ax.set_xticks(x,labels)
ax=axes[1]
for key,offset,color,label in [('time_reduction_pct',-w/2,'#5b9e8b','Main-kernel time reduction'),('cycle_reduction_pct',w/2,'#8a6aab','Elapsed-cycle reduction')]:
    ys=[v[key] for v in p];bars=ax.bar(x+offset,ys,w,color=color,label=label)
    ax.bar_label(bars,labels=[f'{y:+.1f}%' for y in ys],padding=3,fontsize=9)
ax.axhline(0,color='#555555',lw=.7);ax.set_ylim(-13,17)
ax.set_xticks(x,labels);ax.set_ylabel('Reduction (%) | negative = regression')
ax.set_title('Less TMEM reading is not always faster');ax.legend(fontsize=8,loc='upper left');ax.grid(axis='y',alpha=.16)
fig.suptitle('LP-FA4 score-read path control | (1, 40, S, 128) | B300',fontsize=14)
fig.text(.5,.14,'One shared binary: one mode-immediate byte differs. 128 ADD + 64 pack + P stores and MMA retained.\nSkipped block: 4 LDTM.x32 + 4 address instructions + 54 routing moves. Both arms are diagnostic, not correct FA.',ha='center',fontsize=9)
fig.text(.5,.055,'10 warmups, 2 timed launches; NSYS minimum main-kernel device time. NCU is a separate capture.\nCommon 192-register softmax budget; retained values add a loop-carried dependency. No pure-LDTM latency claim.',ha='center',fontsize=9,color='#555555')
(H/'figures').mkdir(exist_ok=True)
for ext in ('png','svg'):fig.savefig(H/'figures'/f'score_read_path.{ext}',dpi=180,bbox_inches='tight')
