"""Measured slopes and batch periods from the matched destination control."""
from pathlib import Path
import json
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import Patch
P=Path(__file__).resolve().parent;H=P/'lp_1cta_sf_destination_v1'
r=json.loads((H/'SUMMARY.json').read_text());assert r['status']=='PASS_MATCHED_SF_SUPPLY'
fig,axes=plt.subplots(1,2,figsize=(11.8,5))
fig.subplots_adjust(left=.075,right=.98,top=.86,bottom=.25,wspace=.28)
colors={0:'#2457A7',1:'#C65728',3:'#31947C'};names={0:'Resident SF',1:'Copy to live SF',3:'Copy to scratch'}
for i,ts in enumerate((0,1)):
    x=[a for a in r['comparisons'] if a['ts']==ts]
    axes[0].bar([i-.23,i,i+.23],[a['service_cycles'] for a in x],width=.22,color=[colors[a['mode']] for a in x])
    for pos,a in zip([i-.23,i,i+.23],x):axes[0].text(pos,a['service_cycles']+3,f"{a['service_cycles']:.0f}",ha='center',fontsize=10)
    for a in x:
        c=next(c for c in r['curves'] if (c['ts'],c['mode'],c['grid'],c['smem'])==(ts,a['mode'],148,190464))
        bs=[x['batch'] for x in c['batch_fits']];ys=[x['iterations_fit']['slope']/x['batch'] for x in c['batch_fits']]
        axes[1].plot(bs,ys,'o-' if ts==0 else 's--',color=colors[a['mode']],label=('SS' if ts==0 else 'TS')+' '+names[a['mode']],markersize=4)
axes[0].set_xticks([0,1],['SS: SMEM A + SMEM B','TS: TMEM A + SMEM B']);axes[0].set_ylim(0,330)
axes[0].set_ylabel('Fitted steady service cycles / K128 group')
axes[0].set_title('Same copy traffic, different destinations')
axes[0].legend(handles=[Patch(facecolor=colors[m],label=names[m]) for m in (0,1,3)],fontsize=8,loc='lower center');axes[0].grid(axis='y',alpha=.2)
axes[1].set_xscale('log',base=4);axes[1].set_xticks([1,4,16,64],['1','4','16','64'])
axes[1].set_ylabel('Fitted cycles / K128 group');axes[1].set_xlabel('Groups between completion waits')
axes[1].set_title('Small batches retain fixed issue/wait costs');axes[1].legend(fontsize=8);axes[1].grid(alpha=.2)
fig.suptitle('Measured 1-CTA SF supply control | 148 SMs | 190,464 B dynamic SMEM',fontsize=13)
fig.text(.5,.055,'10 warmups, 2 samples/config; all modes share kernel code. Live and scratch: 2 copies / group, equal MMA work.\nSlopes are internal service measurements, not end-to-end FA speedups or isolated SMEM port latencies.',ha='center',fontsize=9)
(H/'figures').mkdir(exist_ok=True)
for ext in ('png','svg'):fig.savefig(H/'figures'/f'sf_destination_control.{ext}',dpi=180,bbox_inches='tight')
