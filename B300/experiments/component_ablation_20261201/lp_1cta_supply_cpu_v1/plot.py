"""Plot measured service curves; no simulated pipeline durations."""
from pathlib import Path
import json
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
H=Path(__file__).resolve().parent;r=json.loads((H/'SUMMARY.json').read_text())
fig,axes=plt.subplots(1,2,figsize=(11.8,4.9))
fig.subplots_adjust(left=.07,right=.985,top=.88,bottom=.23,wspace=.22)
for ts,color in [(0,'#2457A7'),(1,'#C65728')]:
    c=next(x for x in r['curves'] if (x['ts'],x['grid'],x['smem'])==(ts,148,190464))
    name='TS: TMEM A + SMEM B' if ts else 'SS: SMEM A + SMEM B'
    bs=[x['batch'] for x in c['batch_fits']];cy=[x['iterations_fit']['slope'] for x in c['batch_fits']]
    axes[0].plot(bs,[y/b for y,b in zip(cy,bs)],'o-',label=name,color=color)
    axes[1].plot(bs,[100*256*b/y for y,b in zip(cy,bs)],'o-',label=name,color=color)
axes[0].axhline(256,ls='--',lw=1,color='#687281',label='Measured large-batch slope: 256 cycles')
axes[0].set_ylabel('Cycles per M128 x N128 x K128 group')
axes[1].set_ylabel('256 x groups / fitted batch cycles (%)')
axes[1].set_ylim(0,105)
for ax in axes:
    ax.set_xscale('log',base=4);ax.set_xticks([1,4,16,64],['1','4','16','64'])
    ax.set_xlabel('Groups between commit + completion waits');ax.grid(alpha=.2);ax.legend(fontsize=8)
fig.suptitle('Measured 1-CTA MXFP8 MMA service | 148 SMs | 190,464 B dynamic SMEM',fontsize=13)
fig.text(.5,.035,'10 warmups, 2 samples/config; fit across 8/32/128 iterations. Per launch: slowest CTA interval.\nRight: service-model ratio, not an NCU whole-kernel utilization metric. No SF-copy or TMA in this test.',ha='center',fontsize=9)
(H/'figures').mkdir(exist_ok=True)
for ext in ('png','svg'):fig.savefig(H/'figures'/f'single_cta_mma_service.{ext}',dpi=180,bbox_inches='tight')
plt.close(fig)
