"""Source-dependency diagram, no timing data and no GPU imports."""
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch

HERE = Path(__file__).resolve().parent
plt.rcParams.update({'font.family': 'DejaVu Sans', 'svg.fonttype': 'none'})
fig, ax = plt.subplots(figsize=(16, 8))
ax.set(xlim=(0, 16), ylim=(0, 8)); ax.axis('off')
fig.text(.04, .94, 'LP-FA4 stats-empty: steady-state dependency model', fontsize=21, weight='bold')
fig.text(.04, .902, 'Source model only. Positions and arrow lengths do not represent time. j = KV processing order.', fontsize=12)
nodes = {}
def box(name, x, y, label, color, width=2.2):
    height=.76
    ax.add_patch(FancyBboxPatch((x-width/2,y-height/2),width,height,boxstyle='round,pad=0.05',
                              facecolor=color,edgecolor='#374151',linewidth=1.2))
    ax.text(x,y,label,ha='center',va='center',fontsize=10.5)
    nodes[name]=(x,y,width,height)
def arrow(a,b,label='',color='#64748b',bend=0, dashed=False):
    x,y,w,h=nodes[a]; X,Y,W,H=nodes[b]
    if abs(X-x)>abs(Y-y):
        s=(x+(w/2 if X>x else -w/2),y); e=(X-(W/2 if X>x else -W/2),Y)
    else:
        s=(x,y+(h/2 if Y>y else -h/2)); e=(X,Y-(H/2 if Y>y else -H/2))
    ax.add_patch(FancyArrowPatch(s,e,arrowstyle='-|>',mutation_scale=14,color=color,
                 linewidth=1.8,connectionstyle=f'arc3,rad={bend}',linestyle='--' if dashed else '-'))
    if label: ax.text((s[0]+e[0])/2,(s[1]+e[1])/2+.10,label,ha='center',va='bottom',fontsize=10,color=color,
                     bbox=dict(facecolor='white',edgecolor='none',pad=1))
for y,label in [(6.8,'softmax 0'),(4.9,'correction\nshared 4 warps'),(3.0,'softmax 1')]:
    ax.axhline(y,color='#e2e8f0',zorder=-1)
    ax.text(.1,y+.65,label,fontsize=12,weight='bold',color='#334155')
box('s0',2.4,6.8,'stats0(j)\nfrom S0(j) ready','#dbeafe')
box('p0',5.6,6.8,'P0(j) publication\nthen row_sum0(j)','#dbeafe')
box('e0',9.0,6.8,'empty0 acquire\nend of softmax0(j)','#fef3c7')
box('n0',13.2,6.8,'softmax0(j+1)\nalso needs S0(j+1)','#dbeafe',3)
box('c0',2.4,4.9,'corr0(j)\nstats0 read / optional O0','#dcfce7',2.8)
box('c1',7.1,4.9,'corr1(j)\nstats1 read / optional O1','#dcfce7',2.8)
box('cn',12.6,4.9,'corr0(j+1)\nstats0(j+1) / optional O0','#dcfce7',3.3)
box('s1',4.5,3.0,'stats1(j)\nfrom S1(j) ready','#e0e7ff')
box('p1',7.7,3.0,'P1(j) publication\nthen row_sum1(j)','#e0e7ff')
box('e1',12.6,3.0,'empty1 acquire\nend of softmax1(j)','#fef3c7',3.3)
arrow('s0','p0'); arrow('p0','e0'); arrow('e0','n0')
arrow('s0','c0','stats0'); arrow('s1','c1','stats1')
arrow('c0','c1','same correction group'); arrow('c1','cn','same correction group')
arrow('c1','e0','release empty0','#b45309')
arrow('cn','e1','release empty1','#b45309')
arrow('s1','p1'); arrow('p1','e1')
arrow('n0','cn','stats0(j+1)',bend=.1)
ax.text(.3,1.8,'Other edges retained by the kernel',fontsize=12,weight='bold')
ax.text(.3,1.35,'P publication + O release gate each PV. The MMA stream orders PV0(j), QK0(j+1), PV1(j), QK1(j+1).',fontsize=11)
ax.text(.3,.96,'S-drain barriers protect QK scale reuse; TMEM load/store fences protect stats, P and O. Empty is an advance token.',fontsize=11)
ax.text(.3,.46,'Special cases: initial empty0 release, final empty1 release, final SMEM row_sum and persistent-work phase transitions.',fontsize=11,color='#9a3412')
fig.subplots_adjust(left=.03,right=.99,bottom=.02,top=.86)
for suffix in ('svg','png'):
    fig.savefig(HERE/f'stats_empty_dependency.{suffix}',dpi=180,facecolor='white')
plt.close(fig)
